from repom.config import config as repom_config

import fast_domain.tasks.alembic as alembic_tasks
from fast_domain.alembic import (
    NAMESPACE,
    alembic_config,
    heads,
)
from fast_domain.tasks.alembic import migrate


def test_namespace_points_to_packaged_revisions():
    assert NAMESPACE.name == "fast_domain"
    assert NAMESPACE.version_table == "alembic_version_fast_domain"
    assert NAMESPACE.squash_revision == "s3f5a7c9e1b4"
    assert NAMESPACE.version_locations.is_dir()
    assert len(
        [
            path
            for path in NAMESPACE.version_locations.glob("*.py")
            if path.name != "__init__.py"
        ]
    ) == 29


def test_alembic_config_uses_namespace_settings(capsys):
    config = alembic_config("sqlite:///:memory:")

    assert config.get_main_option("script_location") == "repom:alembic"
    assert config.get_main_option("version_table") == NAMESPACE.version_table
    assert config.get_version_locations_list() == [str(NAMESPACE.version_locations)]
    assert capsys.readouterr().out == ""


def test_heads_lists_packaged_revision():
    assert heads() == ["ab3d5f7b9c10"]


def test_migrate_task_dry_run_prints_current_and_heads(monkeypatch, capsys):
    monkeypatch.setattr(alembic_tasks, "current", lambda db_url: "revision")
    monkeypatch.setattr(alembic_tasks, "heads", lambda: ["head"])

    migrate.body(None)

    assert capsys.readouterr().out == "Current: revision\nHeads: head\n"


def test_migrate_task_execute_upgrades_requested_revision(monkeypatch):
    calls = []
    monkeypatch.setattr(
        alembic_tasks,
        "upgrade",
        lambda db_url, revision: calls.append((db_url, revision)),
    )

    migrate.body(None, execute=True, revision="target")

    assert calls == [(repom_config.db_url, "target")]
