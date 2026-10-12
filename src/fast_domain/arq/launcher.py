"""Production launcher for Arq workers."""

from __future__ import annotations

import argparse
import math
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from fast_domain.arq.bootstrap import ensure_redis_running
from fast_domain.config import config as fast_domain_config
from fast_domain.invoke.subprocess_runner import (
    get_subprocess_process_group_kwargs,
    is_windows,
    kill_process_group,
    request_task_cancellation,
    send_process_group_signal,
)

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


def run_worker(
    module: str | None = None,
    *,
    cron_enabled: bool = True,
    log_dir: str | Path | None = None,
    drain_timeout: float = 30.0,
) -> int:
    """Start an Arq worker, forward stop signals, and keep a daily log."""
    module_path = validate_worker_module(module or fast_domain_config.arq.worker_module)
    if not math.isfinite(drain_timeout) or drain_timeout < 0:
        raise ValueError("drain_timeout must be a finite, non-negative number")

    ensure_redis_running()

    resolved_log_dir = Path(log_dir) if log_dir is not None else _default_log_dir()
    resolved_log_dir.mkdir(parents=True, exist_ok=True)
    log_path = resolved_log_dir / f"arq-worker-{date.today():%Y-%m-%d}.log"
    environment = os.environ.copy()
    environment["FAST_DOMAIN_ARQ_CRON_ENABLED"] = "1" if cron_enabled else "0"
    environment["FAST_DOMAIN_ARQ_WORKER_MODULE"] = module_path
    command = [sys.executable, "-m", "arq", module_path]

    with log_path.open("a", encoding="utf-8") as log_file:
        process = subprocess.Popen(
            command,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            env=environment,
            **get_subprocess_process_group_kwargs(),
        )

        stop_signal: int | None = None
        drain_deadline: float | None = None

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
            while True:
                wait_timeout = 0.1
                if drain_deadline is not None:
                    wait_timeout = min(wait_timeout, drain_deadline - time.monotonic())
                    if wait_timeout <= 0:
                        kill_process_group(process)
                        returncode = process.wait()
                        break

                try:
                    returncode = process.wait(timeout=wait_timeout)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            for signum, previous_handler in previous_handlers.items():
                signal.signal(signum, previous_handler)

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
    args = parser.parse_args(argv)
    return run_worker(
        args.module,
        cron_enabled=not args.no_cron,
        log_dir=args.log_dir,
        drain_timeout=args.drain_timeout,
    )


if __name__ == "__main__":
    raise SystemExit(main())
