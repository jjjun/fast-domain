from types import SimpleNamespace

import pytest
from invoke import Exit

from fast_domain.tasks import repom as repom_tasks


class FakeContext:
    def __init__(self):
        self.commands = []

    def run(self, command, pty=False):
        self.commands.append((command, pty))


def test_reset_migration_defaults_to_dry_run(monkeypatch, capsys):
    context = FakeContext()
    reset_calls = []

    monkeypatch.setattr(repom_tasks, "fast_domain_config", SimpleNamespace(exec_env="dev"))
    monkeypatch.setattr(repom_tasks, "alembic_reset_main", lambda: reset_calls.append("reset"))

    repom_tasks.reset_migration.body(context)

    output = capsys.readouterr().out
    assert "development-only" in output
    assert "--execute" in output
    assert "uv run alembic revision --autogenerate" in output
    assert reset_calls == []
    assert context.commands == []


def test_reset_migration_execute_runs_reset_revision_and_upgrade(monkeypatch):
    context = FakeContext()
    reset_calls = []

    monkeypatch.setattr(repom_tasks, "fast_domain_config", SimpleNamespace(exec_env="dev"))
    monkeypatch.setattr(repom_tasks, "alembic_reset_main", lambda: reset_calls.append("reset"))

    repom_tasks.reset_migration.body(context, message="baseline", execute=True)

    assert reset_calls == ["reset"]
    assert context.commands == [
        ('uv run alembic revision --autogenerate -m "baseline"', False),
        ("uv run alembic upgrade head", False),
    ]


def test_reset_migration_execute_refuses_production_before_work(monkeypatch, capsys):
    context = FakeContext()
    reset_calls = []

    monkeypatch.setattr(repom_tasks, "fast_domain_config", SimpleNamespace(exec_env="prod"))
    monkeypatch.setattr(repom_tasks, "alembic_reset_main", lambda: reset_calls.append("reset"))

    with pytest.raises(Exit) as exc_info:
        repom_tasks.reset_migration.body(context, execute=True)

    output = capsys.readouterr().out
    assert exc_info.value.code == 1
    assert "refuses to run" in output
    assert "prod" in output
    assert reset_calls == []
    assert context.commands == []


def test_reset_migration_help_describes_execute_requirement():
    assert "destructive" in repom_tasks.reset_migration.__doc__
    assert "execute" in repom_tasks.reset_migration.help
    assert "destructive" in repom_tasks.reset_migration.help["execute"]
