"""Server and arq worker process lifecycle for the runtime E2E orchestrator."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse

import httpx

from fast_domain.config import config as fast_domain_config

if TYPE_CHECKING:
    from fast_domain.scripts.run_e2e import RunConfig

DEFAULT_TERMINATE_TIMEOUT_SECONDS = 10.0
DEFAULT_PORT_RELEASE_TIMEOUT_SECONDS = 5.0
DEFAULT_WORKER_STARTUP_GRACE_SECONDS = 3.0
SERVER_LOG_TAIL_LINES = 80
# Well above arq's own 0.5s default poll_delay, and comfortably above the youtube
# E2E's own request/read/cancel round trip, so the mid-flight download_status ==
# "queued" read in check_download_request_and_cancel is reliable by design rather
# than by luck. Still within the abort timeout budget in
# youtube_download_orchestrator._ABORT_ARQ_JOB_TIMEOUT_SECONDS. See fast-domain#329.
WORKER_POLL_DELAY_SECONDS = 2.0


class OrchestrationFailure(RuntimeError):
    """Raised when the runtime E2E orchestration fails."""


@dataclass
class ManagedServer:
    process: subprocess.Popen
    log_path: Path
    log_file: object


@dataclass
class ManagedWorker:
    process: subprocess.Popen
    log_path: Path
    log_file: object


def _parse_host_port(base_url: str) -> tuple[str, int]:
    parsed = urlparse(base_url)
    if parsed.scheme not in {"http", "https"}:
        raise OrchestrationFailure(f"base URL must be http or https: {base_url}")
    if not parsed.hostname:
        raise OrchestrationFailure(f"base URL must include a host: {base_url}")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    return parsed.hostname, port


def _server_probe_url(base_url: str) -> str:
    return f"{base_url.rstrip('/')}/auth/login"


def is_server_reachable(base_url: str, *, timeout_seconds: float = 2.0) -> bool:
    try:
        with httpx.Client(timeout=timeout_seconds, follow_redirects=False) as client:
            client.get(_server_probe_url(base_url))
        return True
    except httpx.RequestError:
        return False


def wait_for_server(
    base_url: str,
    *,
    timeout_seconds: float,
    process: subprocess.Popen | None = None,
    log_path: Path | None = None,
) -> None:
    deadline = time.monotonic() + timeout_seconds
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        if process is not None and process.poll() is not None:
            log_tail = tail_file(log_path) if log_path is not None else ""
            raise OrchestrationFailure(
                f"server process exited early with code {process.returncode}\n{log_tail}"
            )
        try:
            with httpx.Client(timeout=2.0, follow_redirects=False) as client:
                client.get(_server_probe_url(base_url))
            return
        except httpx.RequestError as exc:
            last_error = exc
            time.sleep(0.5)
    detail = f": {last_error}" if last_error else ""
    log_tail = tail_file(log_path) if log_path is not None else ""
    raise OrchestrationFailure(
        f"server did not become reachable at {base_url} within {timeout_seconds:g}s{detail}\n"
        f"{log_tail}"
    )


def wait_for_worker_startup(
    process: subprocess.Popen,
    *,
    log_path: Path,
    grace_seconds: float = DEFAULT_WORKER_STARTUP_GRACE_SECONDS,
) -> None:
    """Give the arq worker a grace window to fail fast instead of racing its first poll.

    There is no HTTP endpoint to probe here, so this only rules out an immediate crash
    (bad worker_module, Redis unreachable); it does not confirm the worker is polling.
    """
    deadline = time.monotonic() + grace_seconds
    while time.monotonic() < deadline:
        if process.poll() is not None:
            log_tail = tail_file(log_path)
            raise OrchestrationFailure(
                f"arq worker process exited early with code {process.returncode}\n{log_tail}"
            )
        time.sleep(0.2)


def start_server(config: RunConfig) -> ManagedServer:
    env = os.environ.copy()
    env["FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS"] = "0"
    _, port = _parse_host_port(config.base_url)
    env["FAST_DOMAIN_DISABLE_RELOAD"] = "1"
    env["FAST_DOMAIN_SERVER_PORT"] = str(port)
    log_file = tempfile.NamedTemporaryFile(
        mode="w+",
        encoding="utf-8",
        prefix="fast-domain-e2e-server-",
        suffix=".log",
        delete=False,
    )
    command = [sys.executable, "-m", "fast_domain.run"]
    process = subprocess.Popen(
        command,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        env=env,
        text=True,
    )
    return ManagedServer(
        process=process,
        log_path=Path(log_file.name),
        log_file=log_file,
    )


def start_worker(config: RunConfig) -> ManagedWorker:
    env = os.environ.copy()
    # Cron jobs (e.g. periodic assets.verify) would run against whatever this E2E
    # process creates, racing the video E2E's deliberately-crafted asset states.
    # This worker exists only to drain the youtube E2E's own on-demand enqueues.
    env["FAST_DOMAIN_ARQ_CRON_ENABLED"] = "0"
    env["FAST_DOMAIN_ARQ_POLL_DELAY_SECONDS"] = str(WORKER_POLL_DELAY_SECONDS)
    log_file = tempfile.NamedTemporaryFile(
        mode="w+",
        encoding="utf-8",
        prefix=f"fast-domain-e2e-worker-{config.target}-",
        suffix=".log",
        delete=False,
    )
    command = [sys.executable, "-m", "arq", fast_domain_config.arq.worker_module]
    process = subprocess.Popen(
        command,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        env=env,
        text=True,
    )
    return ManagedWorker(
        process=process,
        log_path=Path(log_file.name),
        log_file=log_file,
    )


def tail_file(path: Path | None, *, lines: int = SERVER_LOG_TAIL_LINES) -> str:
    if path is None or not path.exists():
        return ""
    try:
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    tail = "\n".join(content[-lines:])
    if not tail:
        return ""
    return f"server log tail ({path}):\n{tail}"


def stop_server(server: ManagedServer) -> None:
    process = server.process
    if process.poll() is None:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        else:
            process.terminate()
        try:
            process.wait(timeout=DEFAULT_TERMINATE_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            else:
                process.kill()
            process.wait(timeout=DEFAULT_TERMINATE_TIMEOUT_SECONDS)
    if process.poll() is None:
        print(
            f"WARNING: server process did not stop: pid={process.pid}",
            file=sys.stderr,
        )
    try:
        server.log_file.close()
    except Exception:
        pass


def stop_worker(worker: ManagedWorker) -> None:
    process = worker.process
    if process.poll() is None:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        else:
            process.terminate()
        try:
            process.wait(timeout=DEFAULT_TERMINATE_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            else:
                process.kill()
            process.wait(timeout=DEFAULT_TERMINATE_TIMEOUT_SECONDS)
    if process.poll() is None:
        print(
            f"WARNING: arq worker process did not stop: pid={process.pid}",
            file=sys.stderr,
        )
    try:
        worker.log_file.close()
    except Exception:
        pass


def _is_port_listening(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.2):
            return True
    except OSError:
        return False


def _listening_process_id(port: int) -> int | None:
    if os.name != "nt":
        return None
    try:
        completed = subprocess.run(
            ["netstat", "-ano", "-p", "tcp"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return None
    for line in completed.stdout.splitlines():
        fields = line.split()
        if (
            len(fields) >= 5
            and fields[0].upper() == "TCP"
            and fields[3].upper() == "LISTENING"
            and fields[1].rsplit(":", 1)[-1] == str(port)
        ):
            try:
                return int(fields[-1])
            except ValueError:
                return None
    return None


def wait_for_port_release(base_url: str) -> bool:
    host, port = _parse_host_port(base_url)
    deadline = time.monotonic() + DEFAULT_PORT_RELEASE_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if not _is_port_listening(host, port):
            return True
        time.sleep(0.2)
    return not _is_port_listening(host, port)
