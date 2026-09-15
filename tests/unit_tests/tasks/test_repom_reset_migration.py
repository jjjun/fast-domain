import sys
from types import SimpleNamespace

import pytest
from invoke import Exit
from sqlalchemy import create_engine, text

from fast_domain.tasks import repom as repom_tasks


class FakeContext:
    def __init__(self):
        self.commands = []

    def run(self, command, pty=False):
        self.commands.append((command, pty))


class FakeAlembicSetup:
    """Test double injected at the AlembicSetup seam (module attribute)."""

    instances = []

    def __init__(self, project_root, db_url):
        self.project_root = project_root
        self.db_url = db_url
        self.reset_calls = 0
        FakeAlembicSetup.instances.append(self)

    def reset_migrations(self):
        self.reset_calls += 1


@pytest.fixture(autouse=True)
def _reset_fake_alembic_setup():
    FakeAlembicSetup.instances = []
    yield
    FakeAlembicSetup.instances = []


def test_reset_migration_defaults_to_dry_run(monkeypatch, capsys):
    context = FakeContext()

    monkeypatch.setattr(repom_tasks, "fast_domain_config", SimpleNamespace(exec_env="dev"))
    monkeypatch.setattr(repom_tasks, "AlembicSetup", FakeAlembicSetup)

    repom_tasks.reset_migration.body(context)

    output = capsys.readouterr().out
    assert "development-only" in output
    assert "--execute" in output
    assert "uv run alembic revision --autogenerate" in output
    assert FakeAlembicSetup.instances == []
    assert context.commands == []


def test_reset_migration_execute_runs_reset_revision_and_upgrade(monkeypatch):
    context = FakeContext()

    monkeypatch.setattr(repom_tasks, "fast_domain_config", SimpleNamespace(exec_env="dev"))
    monkeypatch.setattr(
        repom_tasks,
        "repom_config",
        SimpleNamespace(root_path="/repo", db_url="sqlite:///:memory:"),
    )
    monkeypatch.setattr(repom_tasks, "AlembicSetup", FakeAlembicSetup)

    repom_tasks.reset_migration.body(context, message="baseline", execute=True)

    assert len(FakeAlembicSetup.instances) == 1
    fake_setup = FakeAlembicSetup.instances[0]
    assert fake_setup.reset_calls == 1
    assert fake_setup.project_root == "/repo"
    assert fake_setup.db_url == "sqlite:///:memory:"
    assert context.commands == [
        ('uv run alembic revision --autogenerate -m "baseline"', False),
        ("uv run alembic upgrade head", False),
    ]


def test_reset_migration_execute_drops_version_table_without_touching_argv(
    monkeypatch, tmp_path
):
    """Exercises the real AlembicSetup against a temporary SQLite database (#389)."""
    db_path = tmp_path / "reset_migration.db"
    db_url = f"sqlite:///{db_path}"

    engine = create_engine(db_url)
    with engine.connect() as conn:
        conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32))"))
        conn.execute(text("INSERT INTO alembic_version VALUES ('deadbeef')"))
        conn.commit()
    engine.dispose()

    context = FakeContext()
    original_argv = list(sys.argv)

    monkeypatch.setattr(repom_tasks, "fast_domain_config", SimpleNamespace(exec_env="dev"))
    monkeypatch.setattr(
        repom_tasks,
        "repom_config",
        SimpleNamespace(root_path=str(tmp_path), db_url=db_url),
    )

    repom_tasks.reset_migration.body(context, execute=True)

    assert sys.argv == original_argv

    verify_engine = create_engine(db_url)
    with verify_engine.connect() as conn:
        result = conn.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' AND name='alembic_version'")
        )
        assert result.fetchone() is None
    verify_engine.dispose()


def test_reset_migration_execute_refuses_production_before_work(monkeypatch, capsys):
    context = FakeContext()

    monkeypatch.setattr(repom_tasks, "fast_domain_config", SimpleNamespace(exec_env="prod"))
    monkeypatch.setattr(repom_tasks, "AlembicSetup", FakeAlembicSetup)

    with pytest.raises(Exit) as exc_info:
        repom_tasks.reset_migration.body(context, execute=True)

    output = capsys.readouterr().out
    assert exc_info.value.code == 1
    assert "refuses to run" in output
    assert "prod" in output
    assert FakeAlembicSetup.instances == []
    assert context.commands == []


def test_reset_migration_help_describes_execute_requirement():
    assert "destructive" in repom_tasks.reset_migration.__doc__
    assert "execute" in repom_tasks.reset_migration.help
    assert "destructive" in repom_tasks.reset_migration.help["execute"]
