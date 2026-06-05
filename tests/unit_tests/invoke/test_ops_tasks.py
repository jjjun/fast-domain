"""Unit tests for root-level operator invoke tasks."""

from __future__ import annotations

import os

import pytest
from invoke import Exit

from fast_domain.invoke.tasks import ops


def test_ops_tasks_are_discoverable_at_root(monkeypatch):
    from fast_domain.config import config
    from fast_domain.invoke.loader import list_tasks_from_config

    monkeypatch.setattr(config.tasks, "task_packages", None)
    monkeypatch.setattr(config.tasks, "enable", True)
    monkeypatch.setattr(config.auth, "enable", False)
    monkeypatch.setattr(config.arq, "enable", False)
    monkeypatch.setattr(config.assets, "enable", False)
    monkeypatch.setattr(config.info, "enable", False)
    monkeypatch.setattr(
        "fast_domain.invoke.loader._ensure_models_loaded_for_tasks",
        lambda: None,
    )

    packages = config.get_task_packages()
    task_names = {name for name, _task in list_tasks_from_config()}

    assert "fast_domain.invoke.tasks" in packages
    assert {"server", "create-admin", "user-passwd"}.issubset(task_names)
    assert "ops.server" not in task_names
    assert "ops.create-admin" not in task_names
    assert "ops.user-passwd" not in task_names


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


def test_server_task_prepends_root_path_to_pythonpath_once(monkeypatch, tmp_path):
    from fast_domain.config import config

    calls: list[str] = []
    existing_path = str(tmp_path / "existing")
    root_path = tmp_path / "project"

    monkeypatch.setattr(config, "root_path", root_path)
    monkeypatch.setenv("PYTHONPATH", existing_path)
    monkeypatch.setattr("fast_domain.run.main", lambda: calls.append("run"))

    ops.server.body(None)
    ops.server.body(None)

    parts = os.environ["PYTHONPATH"].split(os.pathsep)
    assert calls == ["run", "run"]
    assert parts[0] == str(root_path)
    assert parts.count(str(root_path)) == 1
    assert existing_path in parts
