"""Unit tests for the root-level operator commands of the auth task package."""

from __future__ import annotations

import pytest
from invoke import Exit

from fast_domain.auth.tasks import ops

_FEATURES = ("auth", "tasks", "arq", "assets", "info", "ai", "errorlog")


def _resolve_tasks(monkeypatch, *enabled: str) -> tuple[list[str], dict[str, object]]:
    """Return the resolved task packages and tasks with only ``enabled`` features on."""
    from fast_domain.config import config
    from fast_domain.invoke.loader import list_tasks_from_config

    monkeypatch.setattr(config.tasks, "task_packages", None)
    for feature in _FEATURES:
        monkeypatch.setattr(getattr(config, feature), "enable", feature in enabled)
    # A package that fails to import must fail the test instead of looking absent.
    monkeypatch.setattr(config, "discovery_strict", True)
    monkeypatch.setattr(
        "fast_domain.invoke.loader._ensure_models_loaded_for_tasks",
        lambda: [],
    )

    return config.get_task_packages(), dict(list_tasks_from_config())


@pytest.mark.parametrize("enabled", [("auth",), ("auth", "tasks")])
def test_operator_commands_are_root_commands_when_auth_is_enabled(
    monkeypatch, enabled
):
    packages, tasks = _resolve_tasks(monkeypatch, *enabled)

    assert "fast_domain.auth.tasks" in packages
    assert tasks["create-admin"] is ops.create_admin
    assert tasks["user-passwd"] is ops.user_passwd
    assert "ops.create-admin" not in tasks
    assert "ops.user-passwd" not in tasks
    # The namespaced task of the same function name is a different command.
    assert tasks["auth.create-admin"] is not ops.create_admin


def test_operator_commands_are_absent_when_auth_is_disabled(monkeypatch):
    packages, tasks = _resolve_tasks(monkeypatch, "tasks")

    assert "fast_domain.auth.tasks" not in packages
    assert "fast_domain.invoke.tasks" in packages
    assert "create-admin" not in tasks
    assert "user-passwd" not in tasks
    assert "ops.create-admin" not in tasks
    assert "ops.user-passwd" not in tasks
    assert "auth.create-admin" not in tasks


def test_create_admin_task_delegates_to_cli_main(monkeypatch):
    calls: list[list[str]] = []

    def fake_main(argv):
        calls.append(argv)
        return 0

    monkeypatch.setattr("fast_domain.auth.scripts.create_admin.main", fake_main)

    ops.create_admin.body(
        None,
        email="admin@example.com",
        password="secret",
        display_name="Admin User",
    )
    ops.create_admin.body(None)

    assert calls == [
        [
            "--email",
            "admin@example.com",
            "--password",
            "secret",
            "--display-name",
            "Admin User",
        ],
        [],
    ]


def test_create_admin_task_raises_invoke_exit_on_cli_failure(monkeypatch):
    monkeypatch.setattr("fast_domain.auth.scripts.create_admin.main", lambda argv: 1)

    with pytest.raises(Exit) as exc_info:
        ops.create_admin.body(None, email="admin@example.com")

    assert exc_info.value.code == 1


def test_user_passwd_task_delegates_to_cli_main(monkeypatch):
    calls: list[list[str]] = []

    def fake_main(argv):
        calls.append(argv)
        return 0

    monkeypatch.setattr("fast_domain.auth.scripts.user_passwd.main", fake_main)

    ops.user_passwd.body(None, email="user@example.com")

    assert calls == [["--email", "user@example.com"]]


def test_user_passwd_task_raises_invoke_exit_on_cli_failure(monkeypatch):
    monkeypatch.setattr("fast_domain.auth.scripts.user_passwd.main", lambda argv: 1)

    with pytest.raises(Exit) as exc_info:
        ops.user_passwd.body(None, email="user@example.com")

    assert exc_info.value.code == 1


def test_user_passwd_task_requires_email(capsys):
    with pytest.raises(Exit) as exc_info:
        ops.user_passwd.body(None)

    output = capsys.readouterr().out
    assert exc_info.value.code == 1
    assert "email is required" in output
