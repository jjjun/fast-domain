"""Unit tests for root-level operator invoke tasks."""

from __future__ import annotations

import os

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
        lambda: [],
    )

    packages = config.get_task_packages()
    task_names = {name for name, _task in list_tasks_from_config()}

    assert "fast_domain.invoke.tasks" in packages
    assert "server" in task_names
    assert "ops.server" not in task_names
    # create-admin and user-passwd belong to the auth task package, which is
    # not resolved here.
    assert "fast_domain.auth.tasks" not in packages
    assert not {"create-admin", "user-passwd"} & task_names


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
