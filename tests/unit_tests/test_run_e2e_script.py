from __future__ import annotations

from types import SimpleNamespace

import pytest

from fast_domain.scripts import run_e2e


def _config(
    target: str,
    *,
    script_args: list[str] | None = None,
) -> run_e2e.RunConfig:
    return run_e2e.RunConfig(
        target=target,
        base_url="http://localhost:8111",
        admin_email="admin@localhost",
        admin_password="admin123",
        no_server=True,
        keep_server_on_failure=False,
        server_timeout_seconds=1.0,
        script_args=script_args or [],
    )


def test_parser_keeps_video_pass_through_args() -> None:
    parser = run_e2e.build_parser()
    args = parser.parse_args(["video", "--cases", "all"])

    config = run_e2e.config_from_args(args)

    assert config.target == "video"
    assert config.script_args == ["--cases", "all"]


def test_cases_for_video_passes_common_and_script_args() -> None:
    cases = run_e2e.cases_for_target(_config("video", script_args=["--cases", "all"]))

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
    cases = run_e2e.cases_for_target(_config("all"))

    assert [case.name for case in cases] == ["video", "youtube"]


def test_cases_for_all_rejects_pass_through_args() -> None:
    with pytest.raises(run_e2e.OrchestrationFailure, match="does not accept"):
        run_e2e.cases_for_target(_config("all", script_args=["--cases", "all"]))


def test_is_child_help_request_only_matches_single_script_targets() -> None:
    assert run_e2e.is_child_help_request(_config("video", script_args=["--help"]))
    assert run_e2e.is_child_help_request(_config("youtube", script_args=["-h"]))
    assert not run_e2e.is_child_help_request(_config("all", script_args=["--help"]))
    assert not run_e2e.is_child_help_request(_config("video", script_args=["--cases", "all"]))


def test_ensure_admin_user_skips_creation_when_login_succeeds() -> None:
    created: list[tuple[str, str]] = []

    run_e2e.ensure_admin_user(
        _config("video"),
        login_check=lambda *args, **kwargs: True,
        admin_creator=lambda **kwargs: created.append((kwargs["email"], kwargs["password"])),
    )

    assert created == []


def test_ensure_admin_user_creates_after_failed_login() -> None:
    login_results = iter([False, True])
    created: list[tuple[str, str]] = []

    run_e2e.ensure_admin_user(
        _config("video"),
        login_check=lambda *args, **kwargs: next(login_results),
        admin_creator=lambda **kwargs: created.append((kwargs["email"], kwargs["password"])),
    )

    assert created == [("admin@localhost", "admin123")]


def test_ensure_admin_user_fails_when_login_still_fails_after_creation() -> None:
    with pytest.raises(run_e2e.OrchestrationFailure, match="login still failed"):
        run_e2e.ensure_admin_user(
            _config("video"),
            login_check=lambda *args, **kwargs: False,
            admin_creator=lambda **kwargs: None,
        )


def test_case_needs_arq_worker_true_only_for_youtube() -> None:
    video_case, youtube_case = run_e2e.cases_for_target(_config("all"))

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

    cases = run_e2e.cases_for_target(_config("all"))
    run_e2e.run_e2e_cases(cases, config=_config("all"), manage_worker=True)

    assert events == ["run:video", "start_worker", "run:youtube", "stop_worker"]


def test_run_e2e_cases_never_starts_worker_when_manage_worker_is_false(monkeypatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(run_e2e, "start_worker", lambda _config: calls.append("start_worker"))
    monkeypatch.setattr(
        "fast_domain.scripts.youtube_asset_download_e2e.main", lambda _args: 0
    )

    cases = run_e2e.cases_for_target(_config("youtube"))
    run_e2e.run_e2e_cases(cases, config=_config("youtube"), manage_worker=False)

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
    monkeypatch.setattr(run_e2e, "ensure_admin_user", lambda _config: None)
    monkeypatch.setattr(run_e2e, "run_e2e_cases", fail_e2e_cases)
    monkeypatch.setattr(run_e2e, "wait_for_port_release", lambda _base_url: True)
    config = _config("video")
    config.no_server = False

    with pytest.raises(run_e2e.OrchestrationFailure, match="video E2E failed"):
        run_e2e.run(config)

    assert "WARNING: server process did not stop: pid=123" in capsys.readouterr().err
