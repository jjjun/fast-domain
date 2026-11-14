"""Runtime E2E orchestration for agent-friendly asset checks."""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass
from typing import Callable, Sequence

import httpx

from fast_domain.config import config as fast_domain_config
from fast_domain.scripts._asset_e2e_client import post_login
from fast_domain.scripts._e2e_process import (
    ManagedProcess,
    OrchestrationFailure,
    is_server_reachable,
    listening_process_id,
    parse_host_port,
    start_server,
    start_worker,
    stop_process,
    wait_for_port_release,
    wait_for_server,
    wait_for_worker_startup,
)

DEFAULT_SERVER_TIMEOUT_SECONDS = 60.0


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
    create_admin: bool = False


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
        help=(
            "fast-domain API base URL. The command starts its own server here and fails "
            "if something already answers; use --no-server to reuse a running server."
        ),
    )
    parser.add_argument(
        "--no-server",
        action="store_true",
        help=(
            "do not start a server; send the admin credentials to the server already "
            "running at --base-url (its identity is not verified first)"
        ),
    )
    parser.add_argument(
        "--create-admin",
        action="store_true",
        help=(
            "allow creating the admin user in the configured database when login fails "
            "on a server this command did not start (always allowed for its own server)"
        ),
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
        create_admin=bool(args.create_admin),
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
            follow_redirects=False,
        ) as client:
            response = post_login(client, email=email, password=password)
    except httpx.RequestError as exc:
        raise OrchestrationFailure(f"admin login request failed: {exc}") from exc
    if response.status_code == 200:
        return True
    if response.status_code in {400, 401}:
        return False
    if response.is_redirect:
        raise OrchestrationFailure(
            f"admin login was answered with a redirect (HTTP {response.status_code}); "
            "redirects are not followed so the credentials are not re-sent"
        )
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
    allow_admin_creation: bool = False,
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

    if not allow_admin_creation:
        raise OrchestrationFailure(
            f"admin login failed for {config.admin_email} on a server this command did not "
            "start; not creating an admin user. Pass the correct --admin-email / "
            "--admin-password, or pass --create-admin to create the user in the "
            "configured database."
        )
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
        managed_worker: ManagedProcess | None = None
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
                stop_process(managed_worker)
                print("arq worker stopped")


def run(config: RunConfig) -> None:
    os.environ["FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS"] = "0"
    cases = cases_for_target(config)
    if is_child_help_request(config):
        run_e2e_cases(cases, config=config)
        return

    managed_server: ManagedProcess | None = None
    started_server = False

    print(f"base_url={config.base_url}")
    print("FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS=0 is set for this E2E process")

    try:
        if config.no_server:
            print("server startup skipped by --no-server")
            wait_for_server(config.base_url, timeout_seconds=config.server_timeout_seconds)
        elif is_server_reachable(config.base_url):
            raise OrchestrationFailure(
                f"something already answers at {config.base_url}; refusing to send the admin "
                "credentials to a server this command did not start. Stop it or choose "
                "another port (FAST_DOMAIN_SERVER_PORT / --base-url), or pass --no-server "
                "to reuse it deliberately."
            )
        else:
            host, port = parse_host_port(config.base_url)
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

        ensure_admin_user(config, allow_admin_creation=started_server or config.create_admin)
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
            stop_process(managed_server)
            print("server stopped")
            if not wait_for_port_release(config.base_url):
                _, port = parse_host_port(config.base_url)
                pid = listening_process_id(port)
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
