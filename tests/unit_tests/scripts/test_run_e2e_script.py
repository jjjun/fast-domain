from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from fast_domain.scripts import run_e2e
from tests.fixtures.e2e import make_run_config


def test_parser_keeps_video_pass_through_args() -> None:
    parser = run_e2e.build_parser()
    args = parser.parse_args(["video", "--cases", "all"])

    config = run_e2e.config_from_args(args)

    assert config.target == "video"
    assert config.script_args == ["--cases", "all"]


def test_cases_for_video_passes_common_and_script_args() -> None:
    cases = run_e2e.cases_for_target(make_run_config("video", script_args=["--cases", "all"]))

    assert len(cases) == 1
    assert cases[0].name == "video"
    assert cases[0].module_name == "fast_domain.scripts.video_asset_verification_e2e"
    assert cases[0].args == [
        "--base-url",
        "http://localhost:8111",
        "--email",
        "admin@localhost",
        "--password",
        "admin123",
        "--cases",
        "all",
    ]


def test_cases_for_all_runs_video_then_youtube() -> None:
    cases = run_e2e.cases_for_target(make_run_config("all"))

    assert [case.name for case in cases] == ["video", "youtube"]


def test_cases_for_all_rejects_pass_through_args() -> None:
    with pytest.raises(run_e2e.OrchestrationFailure, match="does not accept"):
        run_e2e.cases_for_target(make_run_config("all", script_args=["--cases", "all"]))


def test_is_child_help_request_only_matches_single_script_targets() -> None:
    assert run_e2e.is_child_help_request(make_run_config("video", script_args=["--help"]))
    assert run_e2e.is_child_help_request(make_run_config("youtube", script_args=["-h"]))
    assert not run_e2e.is_child_help_request(make_run_config("all", script_args=["--help"]))
    assert not run_e2e.is_child_help_request(make_run_config("video", script_args=["--cases", "all"]))


def test_ensure_admin_user_skips_creation_when_login_succeeds() -> None:
    created: list[tuple[str, str]] = []

    run_e2e.ensure_admin_user(
        make_run_config("video"),
        login_check=lambda *args, **kwargs: True,
        admin_creator=lambda **kwargs: created.append((kwargs["email"], kwargs["password"])),
    )

    assert created == []


def test_ensure_admin_user_creates_after_failed_login() -> None:
    login_results = iter([False, True])
    created: list[tuple[str, str]] = []

    run_e2e.ensure_admin_user(
        make_run_config("video"),
        allow_admin_creation=True,
        login_check=lambda *args, **kwargs: next(login_results),
        admin_creator=lambda **kwargs: created.append((kwargs["email"], kwargs["password"])),
    )

    assert created == [("admin@localhost", "admin123")]


def test_ensure_admin_user_refuses_creation_unless_allowed() -> None:
    login_calls: list[str] = []
    created: list[str] = []

    def failing_login(base_url, **_kwargs):
        login_calls.append(base_url)
        return False

    with pytest.raises(run_e2e.OrchestrationFailure, match="not creating an admin user"):
        run_e2e.ensure_admin_user(
            make_run_config("video"),
            login_check=failing_login,
            admin_creator=lambda **kwargs: created.append(kwargs["email"]),
        )

    assert created == []
    assert len(login_calls) == 1


def test_ensure_admin_user_fails_when_login_still_fails_after_creation() -> None:
    with pytest.raises(run_e2e.OrchestrationFailure, match="login still failed"):
        run_e2e.ensure_admin_user(
            make_run_config("video"),
            allow_admin_creation=True,
            login_check=lambda *args, **kwargs: False,
            admin_creator=lambda **kwargs: None,
        )


def test_case_needs_arq_worker_true_only_for_youtube() -> None:
    video_case, youtube_case = run_e2e.cases_for_target(make_run_config("all"))

    assert not run_e2e.case_needs_arq_worker(video_case)
    assert run_e2e.case_needs_arq_worker(youtube_case)


def test_run_e2e_cases_starts_worker_only_around_the_youtube_case(monkeypatch) -> None:
    events: list[str] = []

    def fake_start_worker(_config):
        events.append("start_worker")
        return SimpleNamespace(
            process=SimpleNamespace(poll=lambda: None),
            log_path="worker.log",
            log_file=SimpleNamespace(close=lambda: None),
        )

    monkeypatch.setattr(run_e2e, "start_worker", fake_start_worker)
    monkeypatch.setattr(run_e2e, "wait_for_worker_startup", lambda *args, **kwargs: None)
    monkeypatch.setattr(run_e2e, "stop_process", lambda _worker: events.append("stop_worker"))

    def fake_main(module_name):
        def _main(_args):
            events.append(f"run:{module_name}")
            return 0

        return _main

    monkeypatch.setattr(
        "fast_domain.scripts.video_asset_verification_e2e.main",
        fake_main("video"),
    )
    monkeypatch.setattr(
        "fast_domain.scripts.youtube_asset_download_e2e.main",
        fake_main("youtube"),
    )

    cases = run_e2e.cases_for_target(make_run_config("all"))
    run_e2e.run_e2e_cases(cases, config=make_run_config("all"), manage_worker=True)

    assert events == ["run:video", "start_worker", "run:youtube", "stop_worker"]


def test_run_e2e_cases_never_starts_worker_when_manage_worker_is_false(monkeypatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(run_e2e, "start_worker", lambda _config: calls.append("start_worker"))
    monkeypatch.setattr(
        "fast_domain.scripts.youtube_asset_download_e2e.main", lambda _args: 0
    )

    cases = run_e2e.cases_for_target(make_run_config("youtube"))
    run_e2e.run_e2e_cases(cases, config=make_run_config("youtube"), manage_worker=False)

    assert calls == []


def test_run_preserves_e2e_failure_when_server_does_not_stop(monkeypatch, capsys) -> None:
    class Process:
        pid = 123

        def poll(self):
            return None

        def terminate(self):
            pass

        def wait(self, timeout):
            pass

    server = SimpleNamespace(
        process=Process(),
        log_path="server.log",
        log_file=SimpleNamespace(close=lambda: None),
        label="server",
    )

    def fail_e2e_cases(_cases, **_kwargs):
        raise run_e2e.OrchestrationFailure("video E2E failed with exit code 1")

    monkeypatch.setattr(run_e2e.os, "name", "posix")
    monkeypatch.setattr(run_e2e, "is_server_reachable", lambda _base_url: False)
    monkeypatch.setattr(run_e2e, "start_server", lambda _config: server)
    monkeypatch.setattr(run_e2e, "wait_for_server", lambda *args, **kwargs: None)
    monkeypatch.setattr(run_e2e, "ensure_admin_user", lambda _config, **_kwargs: None)
    monkeypatch.setattr(run_e2e, "run_e2e_cases", fail_e2e_cases)
    monkeypatch.setattr(run_e2e, "wait_for_port_release", lambda _base_url: True)
    config = make_run_config("video")
    config.no_server = False

    with pytest.raises(run_e2e.OrchestrationFailure, match="video E2E failed"):
        run_e2e.run(config)

    assert "WARNING: server process did not stop: pid=123" in capsys.readouterr().err


def test_parser_create_admin_is_opt_in() -> None:
    parser = run_e2e.build_parser()

    default = run_e2e.config_from_args(parser.parse_args(["video"]))
    opted_in = run_e2e.config_from_args(parser.parse_args(["--create-admin", "video"]))

    assert default.create_admin is False
    assert opted_in.create_admin is True


class _LoginStubHandler(BaseHTTPRequestHandler):
    """Answers like a foreign process that already owns the base URL."""

    def do_GET(self):
        self._answer(405)

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path == "/auth/login":
            self._answer(self.server.login_status, self.server.login_headers)
        else:
            self._answer(404)

    def _answer(self, status, headers=None):
        with self.server.request_lock:
            self.server.requests.append((self.command, self.path))
        self.send_response(status)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format, *args):
        pass


@pytest.fixture
def answering_server():
    """Loopback listener on an ephemeral port that records every request it gets."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _LoginStubHandler)
    server.daemon_threads = True
    server.request_lock = threading.Lock()
    server.requests = []
    server.login_status = 401
    server.login_headers = {}
    server.base_url = f"http://127.0.0.1:{server.server_address[1]}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    yield server

    server.shutdown()
    server.server_close()
    thread.join(timeout=2)


def _login_posts(server) -> list[str]:
    return [path for method, path in server.requests if method == "POST"]


@pytest.fixture
def run_spies(monkeypatch):
    """Record everything `run()` could do once it has decided to use a server."""
    # run() sets this process-wide; setenv makes monkeypatch restore it afterwards.
    monkeypatch.setenv("FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS", "0")
    spies = SimpleNamespace(post_login=[], created_admins=[], started=[], case_runs=[])
    real_post_login = run_e2e.post_login

    def spy_post_login(client, **kwargs):
        spies.post_login.append(kwargs["email"])
        return real_post_login(client, **kwargs)

    monkeypatch.setattr(run_e2e, "post_login", spy_post_login)
    monkeypatch.setattr("repom.utility.load_models", lambda **kwargs: None)
    monkeypatch.setattr(
        "fast_domain.auth.scripts.create_admin.create_admin_user",
        lambda **kwargs: spies.created_admins.append(kwargs["email"]),
    )
    monkeypatch.setattr(run_e2e, "start_server", lambda _config: spies.started.append(True))
    monkeypatch.setattr(run_e2e, "run_e2e_cases", lambda *a, **k: spies.case_runs.append(True))
    return spies


def test_run_fails_closed_when_a_server_already_answers(answering_server, run_spies) -> None:
    config = make_run_config("video")
    config.no_server = False
    config.base_url = answering_server.base_url

    with pytest.raises(run_e2e.OrchestrationFailure, match="something already answers"):
        run_e2e.run(config)

    assert run_spies.post_login == []
    assert run_spies.created_admins == []
    assert run_spies.started == []
    assert run_spies.case_runs == []
    assert _login_posts(answering_server) == []


def test_run_reusing_a_server_does_not_create_admin_by_default(
    answering_server, run_spies
) -> None:
    config = make_run_config("video")
    config.base_url = answering_server.base_url
    answering_server.login_status = 401

    with pytest.raises(run_e2e.OrchestrationFailure, match="not creating an admin user"):
        run_e2e.run(config)

    assert run_spies.created_admins == []
    assert run_spies.case_runs == []
    assert _login_posts(answering_server) == ["/auth/login"]


def test_run_reusing_a_server_creates_admin_with_opt_in(
    answering_server, run_spies, monkeypatch
) -> None:
    config = make_run_config("video")
    config.base_url = answering_server.base_url
    config.create_admin = True
    answering_server.login_status = 401

    def create_and_accept(**kwargs):
        run_spies.created_admins.append(kwargs["email"])
        answering_server.login_status = 200

    monkeypatch.setattr(
        "fast_domain.auth.scripts.create_admin.create_admin_user", create_and_accept
    )

    run_e2e.run(config)

    assert run_spies.created_admins == ["admin@localhost"]
    assert run_spies.case_runs == [True]
    assert _login_posts(answering_server) == ["/auth/login", "/auth/login"]


@pytest.mark.parametrize(
    ("no_server", "create_admin", "expected"),
    [
        (False, False, True),
        (False, True, True),
        (True, False, False),
        (True, True, True),
    ],
)
def test_run_allows_admin_creation_only_for_own_server_or_opt_in(
    monkeypatch, no_server, create_admin, expected
) -> None:
    seen: list[bool] = []
    monkeypatch.setenv("FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS", "0")
    monkeypatch.setattr(run_e2e, "is_server_reachable", lambda _base_url: False)
    monkeypatch.setattr(
        run_e2e,
        "start_server",
        lambda _config: SimpleNamespace(process=SimpleNamespace(poll=lambda: None), log_path="s.log"),
    )
    monkeypatch.setattr(run_e2e, "wait_for_server", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        run_e2e,
        "ensure_admin_user",
        lambda _config, **kwargs: seen.append(kwargs["allow_admin_creation"]),
    )
    monkeypatch.setattr(run_e2e, "run_e2e_cases", lambda *args, **kwargs: None)
    monkeypatch.setattr(run_e2e, "stop_process", lambda _managed: None)
    monkeypatch.setattr(run_e2e, "wait_for_port_release", lambda _base_url: True)
    config = make_run_config("video")
    config.no_server = no_server
    config.create_admin = create_admin

    run_e2e.run(config)

    assert seen == [expected]


def test_login_succeeds_does_not_follow_a_redirect(answering_server) -> None:
    answering_server.login_status = 307
    answering_server.login_headers = {"Location": "/auth/elsewhere"}

    with pytest.raises(run_e2e.OrchestrationFailure, match="redirect"):
        run_e2e.login_succeeds(
            answering_server.base_url, email="admin@localhost", password="admin123"
        )

    assert _login_posts(answering_server) == ["/auth/login"]


def test_login_succeeds_maps_rejected_credentials_to_false(answering_server) -> None:
    assert (
        run_e2e.login_succeeds(
            answering_server.base_url, email="admin@localhost", password="admin123"
        )
        is False
    )
