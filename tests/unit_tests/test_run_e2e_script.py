from __future__ import annotations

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
