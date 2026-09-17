import io
import sys
from pathlib import Path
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

    def __init__(
        self,
        ini_path,
        db_url,
        version_table="alembic_version",
        version_table_schema=None,
        versions_dirs=None,
    ):
        self.ini_path = ini_path
        self.db_url = db_url
        self.version_table = version_table
        self.version_table_schema = version_table_schema
        self.versions_dirs = (
            versions_dirs if versions_dirs is not None else [Path("/repo/alembic/versions")]
        )
        self.reset_calls = 0
        FakeAlembicSetup.instances.append(self)

    @classmethod
    def from_ini(cls, ini_path, db_url):
        return cls(ini_path=ini_path, db_url=db_url)

    def reset_migrations(self):
        self.reset_calls += 1


@pytest.fixture(autouse=True)
def _reset_fake_alembic_setup():
    FakeAlembicSetup.instances = []
    yield
    FakeAlembicSetup.instances = []


@pytest.fixture
def repo_root(tmp_path):
    """A repom root_path with a minimal alembic.ini at the default location."""
    ini_path = tmp_path / "alembic.ini"
    ini_path.write_text("[alembic]\n", encoding="utf-8")
    return tmp_path


def test_reset_migration_defaults_to_dry_run(monkeypatch, capsys, repo_root):
    context = FakeContext()

    monkeypatch.setattr(repom_tasks, "fast_domain_config", SimpleNamespace(exec_env="dev"))
    monkeypatch.setattr(
        repom_tasks,
        "repom_config",
        SimpleNamespace(root_path=str(repo_root), db_url="sqlite:///:memory:"),
    )
    monkeypatch.setattr(repom_tasks, "AlembicSetup", FakeAlembicSetup)

    repom_tasks.reset_migration.body(context)

    output = capsys.readouterr().out
    assert "development-only" in output
    assert "--execute" in output
    assert str(repo_root / "alembic.ini") in output
    assert "alembic_version" in output
    assert str(Path("/repo/alembic/versions")) in output
    assert 'uv run alembic -c "' in output
    assert "revision --autogenerate" in output
    assert len(FakeAlembicSetup.instances) == 1
    assert FakeAlembicSetup.instances[0].reset_calls == 0
    assert context.commands == []


def test_reset_migration_execute_runs_reset_revision_and_upgrade(monkeypatch, repo_root):
    context = FakeContext()

    monkeypatch.setattr(repom_tasks, "fast_domain_config", SimpleNamespace(exec_env="dev"))
    monkeypatch.setattr(
        repom_tasks,
        "repom_config",
        SimpleNamespace(root_path=str(repo_root), db_url="sqlite:///:memory:"),
    )
    monkeypatch.setattr(repom_tasks, "AlembicSetup", FakeAlembicSetup)

    repom_tasks.reset_migration.body(context, message="baseline", execute=True)

    assert len(FakeAlembicSetup.instances) == 1
    fake_setup = FakeAlembicSetup.instances[0]
    assert fake_setup.reset_calls == 1
    assert fake_setup.ini_path == repo_root / "alembic.ini"
    assert fake_setup.db_url == "sqlite:///:memory:"
    ini_path = repo_root / "alembic.ini"
    assert context.commands == [
        (
            f'uv run alembic -c "{ini_path}" revision --autogenerate -m "baseline"',
            False,
        ),
        (f'uv run alembic -c "{ini_path}" upgrade head', False),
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

    ini_path = tmp_path / "alembic.ini"
    ini_path.write_text(
        "[alembic]\n"
        "script_location = alembic\n"
        "version_locations = %(here)s/alembic/versions\n"
        "path_separator = os\n",
        encoding="utf-8",
    )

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


def test_reset_migration_execute_completes_with_cp932_stdout(monkeypatch, tmp_path):
    """A destructive reset must finish even when stdout can't encode the
    check-mark/cross symbols the task used to print (#395); those now use
    the ASCII [OK]/[NG] markers instead.
    """
    db_path = tmp_path / "reset_migration.db"
    db_url = f"sqlite:///{db_path}"

    engine = create_engine(db_url)
    with engine.connect() as conn:
        conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32))"))
        conn.execute(text("INSERT INTO alembic_version VALUES ('deadbeef')"))
        conn.commit()
    engine.dispose()

    ini_path = tmp_path / "alembic.ini"
    ini_path.write_text(
        "[alembic]\n"
        "script_location = alembic\n"
        "version_locations = %(here)s/alembic/versions\n"
        "path_separator = os\n",
        encoding="utf-8",
    )

    context = FakeContext()

    monkeypatch.setattr(repom_tasks, "fast_domain_config", SimpleNamespace(exec_env="dev"))
    monkeypatch.setattr(
        repom_tasks,
        "repom_config",
        SimpleNamespace(root_path=str(tmp_path), db_url=db_url),
    )

    cp932_stdout = io.TextIOWrapper(io.BytesIO(), encoding="cp932")
    monkeypatch.setattr(sys, "stdout", cp932_stdout)

    repom_tasks.reset_migration.body(context, execute=True)

    cp932_stdout.flush()
    output = cp932_stdout.buffer.getvalue().decode("cp932")

    assert "[OK] Migration reset complete!" in output

    verify_engine = create_engine(db_url)
    with verify_engine.connect() as conn:
        result = conn.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' AND name='alembic_version'")
        )
        assert result.fetchone() is None
    verify_engine.dispose()


def test_reset_migration_execute_targets_ini_configured_namespace(monkeypatch, tmp_path):
    """Acceptance scenario: a non-default version table and versions directory."""
    db_path = tmp_path / "reset_migration.db"
    db_url = f"sqlite:///{db_path}"

    engine = create_engine(db_url)
    with engine.connect() as conn:
        conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32))"))
        conn.execute(text("INSERT INTO alembic_version VALUES ('deadbeef')"))
        conn.execute(text("CREATE TABLE alembic_version_ns2 (version_num VARCHAR(32))"))
        conn.execute(text("INSERT INTO alembic_version_ns2 VALUES ('cafef00d')"))
        conn.commit()
    engine.dispose()

    default_versions_dir = tmp_path / "alembic" / "versions"
    default_versions_dir.mkdir(parents=True)
    (default_versions_dir / "__init__.py").touch()
    (default_versions_dir / "0001_default.py").write_text("", encoding="utf-8")

    ns2_versions_dir = tmp_path / "migrations_ns2"
    ns2_versions_dir.mkdir(parents=True)
    (ns2_versions_dir / "__init__.py").touch()
    (ns2_versions_dir / "0001_ns2.py").write_text("", encoding="utf-8")

    ini_path = tmp_path / "alembic_ns2.ini"
    ini_path.write_text(
        "[alembic]\n"
        "script_location = alembic\n"
        "version_locations = %(here)s/migrations_ns2\n"
        "version_table = alembic_version_ns2\n"
        "path_separator = os\n",
        encoding="utf-8",
    )

    context = FakeContext()

    monkeypatch.setattr(repom_tasks, "fast_domain_config", SimpleNamespace(exec_env="dev"))
    monkeypatch.setattr(
        repom_tasks,
        "repom_config",
        SimpleNamespace(root_path=str(tmp_path), db_url=db_url),
    )

    repom_tasks.reset_migration.body(context, ini=str(ini_path), execute=True)

    assert context.commands == [
        (
            f'uv run alembic -c "{ini_path}" revision --autogenerate -m "init"',
            False,
        ),
        (f'uv run alembic -c "{ini_path}" upgrade head', False),
    ]

    verify_engine = create_engine(db_url)
    with verify_engine.connect() as conn:
        remaining_tables = {
            row[0]
            for row in conn.execute(
                text(
                    "SELECT name FROM sqlite_master WHERE type='table' "
                    "AND name IN ('alembic_version', 'alembic_version_ns2')"
                )
            )
        }
    verify_engine.dispose()
    assert remaining_tables == {"alembic_version"}

    assert not (ns2_versions_dir / "0001_ns2.py").exists()
    assert (ns2_versions_dir / "__init__.py").exists()
    assert (default_versions_dir / "0001_default.py").exists()
    assert (default_versions_dir / "__init__.py").exists()


def test_reset_migration_missing_ini_exits_without_side_effects_dry_run(
    monkeypatch, capsys, tmp_path
):
    context = FakeContext()
    missing_ini = tmp_path / "does-not-exist.ini"

    monkeypatch.setattr(repom_tasks, "fast_domain_config", SimpleNamespace(exec_env="dev"))
    monkeypatch.setattr(
        repom_tasks,
        "repom_config",
        SimpleNamespace(root_path=str(tmp_path), db_url="sqlite:///:memory:"),
    )
    monkeypatch.setattr(repom_tasks, "AlembicSetup", FakeAlembicSetup)

    with pytest.raises(Exit) as exc_info:
        repom_tasks.reset_migration.body(context, ini=str(missing_ini))

    output = capsys.readouterr().out
    assert exc_info.value.code == 1
    assert str(missing_ini) in output
    assert FakeAlembicSetup.instances == []
    assert context.commands == []


def test_reset_migration_missing_ini_exits_without_side_effects_execute(
    monkeypatch, capsys, tmp_path
):
    context = FakeContext()
    missing_ini = tmp_path / "does-not-exist.ini"

    monkeypatch.setattr(repom_tasks, "fast_domain_config", SimpleNamespace(exec_env="dev"))
    monkeypatch.setattr(
        repom_tasks,
        "repom_config",
        SimpleNamespace(root_path=str(tmp_path), db_url="sqlite:///:memory:"),
    )
    monkeypatch.setattr(repom_tasks, "AlembicSetup", FakeAlembicSetup)

    with pytest.raises(Exit) as exc_info:
        repom_tasks.reset_migration.body(context, ini=str(missing_ini), execute=True)

    output = capsys.readouterr().out
    assert exc_info.value.code == 1
    assert str(missing_ini) in output
    assert FakeAlembicSetup.instances == []
    assert context.commands == []


def test_reset_migration_execute_refuses_production_before_work(monkeypatch, capsys, tmp_path):
    context = FakeContext()

    monkeypatch.setattr(repom_tasks, "fast_domain_config", SimpleNamespace(exec_env="prod"))
    monkeypatch.setattr(
        repom_tasks,
        "repom_config",
        SimpleNamespace(root_path=str(tmp_path), db_url="sqlite:///:memory:"),
    )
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
    assert "ini" in repom_tasks.reset_migration.help
