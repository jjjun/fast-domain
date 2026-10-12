import json

import pytest
from invoke import Collection, Program

from fast_domain.config import FastDomainConfig, config
from fast_domain.invoke.config import TaskConfig, resolve_task_log_triage_rule_hooks
from fast_domain.invoke.health import build_task_log_triage, format_task_log_triage
from fast_domain.invoke.tasks import tasks as invoke_tasks


def _project_warning(item, logs):
    return [{"type": "project_rule", "count": 1, "log_ids": []}]


def test_format_task_log_triage_renders_all_fields_and_modes():
    payload = {
        "total": 2,
        "window_hours": 24,
        "items": [
            {
                "name": "quiet",
                "api_enabled": True,
                "runs": 1,
                "warnings": [],
                "ok": True,
            },
            {
                "name": "warned",
                "api_enabled": False,
                "runs": 2,
                "warnings": [
                    {
                        "type": "future_rule",
                        "count": 1,
                        "log_ids": [5],
                        "future_detail": "preserved",
                    }
                ],
                "ok": False,
            },
        ],
    }

    compact = format_task_log_triage(payload)
    verbose = format_task_log_triage(payload, verbose=True)

    assert "quiet: OK" in compact
    assert "warned: WARNING" in compact
    assert "future_detail=\"preserved\"" in compact
    assert compact.index('type="future_rule"') < compact.index("count=1")
    assert compact.index("count=1") < compact.index("log_ids=[5]")
    assert "future_detail=\"preserved\"" in verbose
    assert verbose.count("quiet: OK") == 1
    assert "  api_enabled=true" in verbose


def test_triage_rule_hook_adds_warning_and_empty_hook_changes_nothing(
    db_test, monkeypatch
):
    monkeypatch.setattr(
        config.tasks,
        "triage_rule_hooks",
        [f"{__name__}._project_warning"],
    )
    with db_test() as session:
        rows = build_task_log_triage(
            session,
            task_payloads=[{"name": "custom.task"}],
            window_hours=24,
        )
    assert rows[0]["warnings"] == [
        {"type": "project_rule", "count": 1, "log_ids": []}
    ]
    assert rows[0]["ok"] is False

    monkeypatch.setattr(config.tasks, "triage_rule_hooks", [f"{__name__}._empty_hook"])
    with db_test() as session:
        rows = build_task_log_triage(
            session,
            task_payloads=[{"name": "custom.task"}],
            window_hours=24,
        )
    assert rows[0]["warnings"] == []
    assert rows[0]["ok"] is True


def _empty_hook(item, logs):
    return []


def test_invalid_triage_rule_hook_fails_resolution():
    with pytest.raises(RuntimeError, match="Could not resolve Task Log Triage hook"):
        resolve_task_log_triage_rule_hooks(["missing.module.rule"])
    with pytest.raises(RuntimeError, match="dotted callable path"):
        resolve_task_log_triage_rule_hooks(["not-dotted"])
    with pytest.raises(RuntimeError, match="is not callable"):
        resolve_task_log_triage_rule_hooks([f"{__name__}.MP3_LIKE_CONSTANT"])


MP3_LIKE_CONSTANT = "not a callable"


def test_invalid_triage_rule_hook_fails_triage_build(db_test, monkeypatch):
    monkeypatch.setattr(config.tasks, "triage_rule_hooks", ["missing.module.rule"])

    with db_test() as session:
        with pytest.raises(RuntimeError, match="Could not resolve Task Log Triage hook"):
            build_task_log_triage(
                session,
                task_payloads=[{"name": "custom.task"}],
                window_hours=24,
            )


def test_config_init_does_not_import_triage_rule_hooks():
    hook_config = FastDomainConfig(
        tasks=TaskConfig(triage_rule_hooks=["missing.module.rule"]),
        auto_create_dirs=False,
    )

    hook_config.init()

    assert hook_config.tasks.triage_rule_hooks == ["missing.module.rule"]


@pytest.mark.parametrize(
    ("has_warnings", "expected_exit"),
    [(False, 0), (True, 1)],
)
def test_task_log_triage_cli_exit_code(
    monkeypatch, capsys, has_warnings, expected_exit
):
    payload = {
        "total": 1,
        "window_hours": 12.0,
        "items": [
            {
                "name": "custom.task",
                "warnings": (
                    [{"type": "project_rule", "count": 1, "log_ids": []}]
                    if has_warnings
                    else []
                ),
                "ok": not has_warnings,
            }
        ],
    }
    monkeypatch.setattr(
        invoke_tasks, "get_task_log_triage_payload", lambda **kwargs: payload
    )
    program = Program(namespace=Collection(invoke_tasks.task_log_triage))
    argv = [
        "invoke",
        "task-log-triage",
        "--window-hours",
        "12",
        "--stuck-threshold-minutes",
        "30",
        "--json",
    ]

    if expected_exit:
        with pytest.raises(SystemExit) as error:
            program.run(argv)
        assert error.value.code == expected_exit
    else:
        program.run(argv)

    assert json.loads(capsys.readouterr().out) == payload
