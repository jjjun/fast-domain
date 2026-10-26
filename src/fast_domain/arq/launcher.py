"""Production launcher for Arq workers."""

from __future__ import annotations

import argparse
import logging
import math
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path

from basekit.logging import DateNamedDailyFileHandler

from fast_domain.arq.bootstrap import ensure_redis_running
from fast_domain.config import config as fast_domain_config
from fast_domain.invoke.subprocess_runner import (
    get_subprocess_process_group_kwargs,
    is_windows,
    kill_process_group,
    request_task_cancellation,
    send_process_group_signal,
)
from fast_domain.redaction import redact_sensitive_text

logger = logging.getLogger(__name__)

_WORKER_MODULE_PATTERN = r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)+$"


def validate_worker_module(module_path: str | None) -> str:
    """Validate the dotted Python path accepted by the Arq CLI."""
    if not isinstance(module_path, str) or not re.fullmatch(
        _WORKER_MODULE_PATTERN,
        module_path,
    ):
        raise ValueError(
            "worker_module must be a dotted Python path like "
            "'fast_domain.arq.worker.WorkerSettings'"
        )
    return module_path


def _default_log_dir() -> Path:
    if not fast_domain_config.data_path:
        raise ValueError("data_path must be configured when log_dir is omitted")
    return Path(fast_domain_config.data_path) / "logs" / "arq-worker"


def _write_stdout_mirror(text: str) -> None:
    """Write one line to stdout, replacing characters its encoding rejects."""
    stream = sys.stdout
    try:
        stream.write(text)
    except UnicodeEncodeError:
        encoding = stream.encoding or "utf-8"
        stream.write(text.encode(encoding, errors="replace").decode(encoding))
    stream.flush()


def run_worker(
    module: str | None = None,
    *,
    cron_enabled: bool = True,
    log_dir: str | Path | None = None,
    drain_timeout: float = 30.0,
    log_retention_days: int = 30,
) -> int:
    """Start an Arq worker, forward stop signals, and keep a daily log."""
    module_path = validate_worker_module(module or fast_domain_config.arq.worker_module)
    if not math.isfinite(drain_timeout) or drain_timeout < 0:
        raise ValueError("drain_timeout must be a finite, non-negative number")
    if (
        isinstance(log_retention_days, bool)
        or not isinstance(log_retention_days, int)
        or log_retention_days < 1
    ):
        raise ValueError("log_retention_days must be a positive integer")

    ensure_redis_running()

    resolved_log_dir = Path(log_dir) if log_dir is not None else _default_log_dir()
    resolved_log_dir.mkdir(parents=True, exist_ok=True)
    environment = os.environ.copy()
    environment["FAST_DOMAIN_ARQ_CRON_ENABLED"] = "1" if cron_enabled else "0"
    environment["FAST_DOMAIN_ARQ_WORKER_MODULE"] = module_path
    environment["PYTHONUNBUFFERED"] = "1"
    command = [sys.executable, "-m", "arq", module_path]

    output_queue: queue.Queue[str | None] = queue.Queue()
    log_handler = DateNamedDailyFileHandler(
        str(resolved_log_dir / "arq-worker"),
        backup_count=log_retention_days,
    )
    log_handler.terminator = ""
    with closing(log_handler):
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=environment,
            **get_subprocess_process_group_kwargs(),
        )

        def drain_output() -> None:
            try:
                if process.stdout is not None:
                    with process.stdout:
                        for line in process.stdout:
                            output_queue.put(line)
            finally:
                output_queue.put(None)

        output_reader = threading.Thread(
            target=drain_output,
            name="arq-worker-output-reader",
        )
        output_reader.start()

        stop_signal: int | None = None
        drain_deadline: float | None = None
        killed_for_timeout = False
        mirror_enabled = True

        def request_stop(signum: int, frame: object) -> None:
            nonlocal stop_signal, drain_deadline
            if stop_signal is not None:
                return
            stop_signal = signum
            drain_deadline = time.monotonic() + drain_timeout
            if is_windows():
                request_task_cancellation(process)
            else:
                try:
                    send_process_group_signal(process, signum)
                except ProcessLookupError:
                    pass

        previous_handlers = {
            signum: signal.signal(signum, request_stop)
            for signum in (signal.SIGTERM, signal.SIGINT)
        }
        try:
            reader_finished = False
            while not reader_finished or process.poll() is None:
                try:
                    line = output_queue.get(timeout=0.1)
                except queue.Empty:
                    line = ""
                if line is None:
                    reader_finished = True
                elif line:
                    try:
                        output_line = redact_sensitive_text(line)
                    except Exception:
                        line_ending = (
                            "\r\n"
                            if line.endswith("\r\n")
                            else "\n"
                            if line.endswith("\n")
                            else ""
                        )
                        output_line = f"[REDACTION ERROR]{line_ending}"
                    if mirror_enabled:
                        try:
                            _write_stdout_mirror(output_line)
                        except (OSError, ValueError) as exc:
                            # The daily log keeps running without the mirror.
                            mirror_enabled = False
                            logger.warning(
                                "Stopped mirroring arq worker output to stdout: %s: %s",
                                type(exc).__name__,
                                exc,
                            )
                    log_handler.emit(
                        logging.LogRecord(
                            "fast_domain.arq.launcher",
                            logging.INFO,
                            "",
                            0,
                            output_line,
                            (),
                            None,
                        )
                    )

                if (
                    drain_deadline is not None
                    and not killed_for_timeout
                    and process.poll() is None
                    and time.monotonic() >= drain_deadline
                ):
                    kill_process_group(process)
                    process.wait()
                    killed_for_timeout = True
        except BaseException:
            # A failure that escapes the loop must not leave the worker running
            # unsupervised: stop it, honour the drain deadline, then re-raise.
            request_stop(signal.SIGTERM, None)
            if drain_deadline is not None:
                try:
                    process.wait(timeout=max(drain_deadline - time.monotonic(), 0))
                except subprocess.TimeoutExpired:
                    kill_process_group(process)
                    process.wait()
            raise
        finally:
            for signum, previous_handler in previous_handlers.items():
                signal.signal(signum, previous_handler)
            output_reader.join()

        returncode = process.wait()

    if stop_signal == signal.SIGTERM:
        return 143
    if stop_signal == signal.SIGINT:
        return 130
    return returncode


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Start a production Arq worker.")
    parser.add_argument("--module", help="Dotted path to the Arq WorkerSettings")
    parser.add_argument(
        "--no-cron",
        action="store_true",
        help="Start the worker without scheduled jobs.",
    )
    parser.add_argument("--log-dir", type=Path, help="Directory for daily worker logs")
    parser.add_argument(
        "--drain-timeout",
        type=float,
        default=30.0,
        help="Seconds to wait for the worker to stop before killing its process group",
    )
    parser.add_argument(
        "--log-retention-days",
        type=int,
        default=30,
        help="Number of daily worker log files to retain",
    )
    args = parser.parse_args(argv)
    return run_worker(
        args.module,
        cron_enabled=not args.no_cron,
        log_dir=args.log_dir,
        drain_timeout=args.drain_timeout,
        log_retention_days=args.log_retention_days,
    )


if __name__ == "__main__":
    raise SystemExit(main())
