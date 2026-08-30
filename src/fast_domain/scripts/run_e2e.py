"""Runtime E2E orchestration for agent-friendly asset checks."""

from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence
from urllib.parse import urlparse

import httpx

from fast_domain.config import config as fast_domain_config

DEFAULT_SERVER_TIMEOUT_SECONDS = 60.0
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


@dataclass(frozen=True)
class E2ECase:
    name: str
    module_name: str
    args: list[str]


@dataclass
class RunConfig:
    target: str
    base_url: str
    admin_email: str
    admin_password: str
    no_server: bool
    keep_server_on_failure: bool
    server_timeout_seconds: float
    script_args: list[str]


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


def default_base_url() -> str:
    port = fast_domain_config.server_port or "8110"
    return f"http://localhost:{port}"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Start a fast-domain API server when needed, ensure an admin user, "
            "run runtime E2E checks, and tear the server down."
        )
    )
    parser.add_argument(
        "--base-url",
        default=default_base_url(),
        help="fast-domain API base URL. If it is already reachable, no server is started.",
    )
    parser.add_argument(
        "--no-server",
        action="store_true",
        help="do not start a server; use the server at --base-url",
    )
    parser.add_argument(
        "--admin-email",
        default=fast_domain_config.auth.default_admin_email,
        help="admin email used for /auth/login and automatic creation",
    )
    parser.add_argument(
        "--admin-password",
        default=fast_domain_config.auth.default_admin_password,
        help="admin password used for /auth/login and automatic creation",
    )
    parser.add_argument(
        "--server-timeout",
        type=float,
        default=DEFAULT_SERVER_TIMEOUT_SECONDS,
        help="seconds to wait for the API server to become reachable",
    )
    parser.add_argument(
        "--keep-server-on-failure",
        action="store_true",
        help="leave a server started by this command running when an E2E check fails",
    )

    parser.add_argument("target", choices=("youtube", "video", "all"))
    parser.add_argument(
        "script_args",
        nargs=argparse.REMAINDER,
        help="arguments passed through to the selected E2E script",
    )
    return parser


def config_from_args(args: argparse.Namespace) -> RunConfig:
    return RunConfig(
        target=args.target,
        base_url=str(args.base_url).rstrip("/"),
        admin_email=args.admin_email,
        admin_password=args.admin_password,
        no_server=bool(args.no_server),
        keep_server_on_failure=bool(args.keep_server_on_failure),
        server_timeout_seconds=float(args.server_timeout),
        script_args=list(args.script_args or []),
    )


def _common_script_args(config: RunConfig) -> list[str]:
    return [
        "--base-url",
        config.base_url,
        "--email",
        config.admin_email,
        "--password",
        config.admin_password,
    ]


def cases_for_target(config: RunConfig) -> list[E2ECase]:
    common_args = _common_script_args(config)
    if config.target == "youtube":
        return [
            E2ECase(
                name="youtube",
                module_name="fast_domain.scripts.youtube_asset_download_e2e",
                args=[*common_args, *config.script_args],
            )
        ]
    if config.target == "video":
        return [
            E2ECase(
                name="video",
                module_name="fast_domain.scripts.video_asset_verification_e2e",
                args=[*common_args, *config.script_args],
            )
        ]
    if config.target == "all":
        if config.script_args:
            raise OrchestrationFailure(
                "The 'all' target does not accept pass-through script arguments. "
                "Run 'e2e video ...' or 'e2e youtube ...' for script-specific options."
            )
        return [
            E2ECase(
                name="video",
                module_name="fast_domain.scripts.video_asset_verification_e2e",
                args=common_args,
            ),
            E2ECase(
                name="youtube",
                module_name="fast_domain.scripts.youtube_asset_download_e2e",
                args=common_args,
            ),
        ]
    raise OrchestrationFailure(f"unsupported E2E target: {config.target}")


def is_child_help_request(config: RunConfig) -> bool:
    return config.target in {"youtube", "video"} and any(
        arg in {"-h", "--help"} for arg in config.script_args
    )


def case_needs_arq_worker(case: E2ECase) -> bool:
    """The youtube E2E enqueues real arq jobs; nothing else in this harness does.

    Scoped per case rather than per run: video assets also auto-enqueue an arq
    verify_asset_job on create (AssetVerificationDispatcher), which a worker running
    for the whole 'all' run would race against the video E2E's own synchronous
    verification calls. Starting the worker only around the youtube case avoids that.
    """
    return case.name == "youtube"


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


def login_succeeds(
    base_url: str,
    *,
    email: str,
    password: str,
    timeout_seconds: float = 10.0,
) -> bool:
    try:
        with httpx.Client(
            base_url=base_url,
            timeout=timeout_seconds,
            follow_redirects=True,
        ) as client:
            response = client.post(
                "/auth/login",
                data={"username": email, "password": password},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
    except httpx.RequestError as exc:
        raise OrchestrationFailure(f"admin login request failed: {exc}") from exc
    if response.status_code == 200:
        return True
    if response.status_code in {400, 401}:
        return False
    raise OrchestrationFailure(
        f"admin login returned unexpected HTTP {response.status_code}: {response.text[:1000]}"
    )


def create_admin_user_for_e2e(*, email: str, password: str) -> None:
    try:
        from repom.utility import load_models

        load_models(context="e2e_admin")
    except ImportError:
        pass
    except Exception as exc:
        print(f"WARNING: failed to load models before admin creation: {exc}", file=sys.stderr)

    from fast_domain.auth.scripts.create_admin import create_admin_user

    try:
        create_admin_user(
            email=email,
            password=password,
            role=fast_domain_config.auth.default_admin_role,
        )
    except ValueError as exc:
        if "already exists" not in str(exc):
            raise
        print(f"Admin user already exists: {email}")


def ensure_admin_user(
    config: RunConfig,
    *,
    login_check: Callable[..., bool] = login_succeeds,
    admin_creator: Callable[..., None] = create_admin_user_for_e2e,
) -> None:
    if login_check(
        config.base_url,
        email=config.admin_email,
        password=config.admin_password,
    ):
        print(f"Admin login succeeded for {config.admin_email}")
        return

    print(f"Admin login failed for {config.admin_email}; creating admin user")
    admin_creator(email=config.admin_email, password=config.admin_password)
    if login_check(
        config.base_url,
        email=config.admin_email,
        password=config.admin_password,
    ):
        print(f"Admin login succeeded after creation for {config.admin_email}")
        return
    raise OrchestrationFailure(
        f"admin user was created or already existed, but login still failed: {config.admin_email}"
    )


def run_e2e_cases(
    cases: Sequence[E2ECase],
    *,
    config: RunConfig,
    manage_worker: bool = False,
) -> None:
    for index, case in enumerate(cases, start=1):
        print(f"[{index}/{len(cases)}] running {case.name} E2E")
        managed_worker: ManagedWorker | None = None
        if manage_worker and case_needs_arq_worker(case):
            print(f"starting arq worker: {fast_domain_config.arq.worker_module}")
            managed_worker = start_worker(config)
            wait_for_worker_startup(managed_worker.process, log_path=managed_worker.log_path)
            print(f"arq worker started; log={managed_worker.log_path}")
        try:
            if case.module_name.endswith("youtube_asset_download_e2e"):
                from fast_domain.scripts import youtube_asset_download_e2e as module
            elif case.module_name.endswith("video_asset_verification_e2e"):
                from fast_domain.scripts import video_asset_verification_e2e as module
            else:
                raise OrchestrationFailure(f"unsupported E2E module: {case.module_name}")
            exit_code = module.main(case.args)
            if exit_code != 0:
                raise OrchestrationFailure(f"{case.name} E2E failed with exit code {exit_code}")
            print(f"[{index}/{len(cases)}] completed {case.name} E2E")
        finally:
            if managed_worker is not None:
                stop_worker(managed_worker)
                print("arq worker stopped")


def run(config: RunConfig) -> None:
    os.environ["FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS"] = "0"
    cases = cases_for_target(config)
    if is_child_help_request(config):
        run_e2e_cases(cases, config=config)
        return

    managed_server: ManagedServer | None = None
    started_server = False

    print(f"base_url={config.base_url}")
    print("FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS=0 is set for this E2E process")

    try:
        if config.no_server:
            print("server startup skipped by --no-server")
            wait_for_server(config.base_url, timeout_seconds=config.server_timeout_seconds)
        elif is_server_reachable(config.base_url):
            print(
                f"WARNING: existing server detected at {config.base_url}; startup skipped",
                file=sys.stderr,
            )
        else:
            host, port = _parse_host_port(config.base_url)
            print(f"starting API server for {host}:{port}")
            managed_server = start_server(config)
            started_server = True
            wait_for_server(
                config.base_url,
                timeout_seconds=config.server_timeout_seconds,
                process=managed_server.process,
                log_path=managed_server.log_path,
            )
            print(f"server is reachable; log={managed_server.log_path}")

        ensure_admin_user(config)
        run_e2e_cases(cases, config=config, manage_worker=started_server)
    except Exception:
        if (
            managed_server is not None
            and started_server
            and config.keep_server_on_failure
            and managed_server.process.poll() is None
        ):
            print(
                f"server kept running for debugging: pid={managed_server.process.pid} "
                f"log={managed_server.log_path}",
                file=sys.stderr,
            )
            managed_server = None
        raise
    finally:
        if managed_server is not None and started_server:
            stop_server(managed_server)
            print("server stopped")
            if not wait_for_port_release(config.base_url):
                _, port = _parse_host_port(config.base_url)
                pid = _listening_process_id(port)
                pid_detail = f" pid={pid}" if pid is not None else ""
                print(
                    f"WARNING: server teardown left port {port} listening{pid_detail}",
                    file=sys.stderr,
                )


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    config = config_from_args(args)
    try:
        run(config)
    except OrchestrationFailure as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
