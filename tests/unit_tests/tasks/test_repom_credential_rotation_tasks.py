from io import StringIO
from types import SimpleNamespace

import pytest

from fast_domain.invoke.loader import list_tasks_from_packages
from fast_domain.tasks.repom import pgadmin, postgres, redis


def test_postgres_rotate_credentials_delegates_to_repom(monkeypatch, capsys):
    captured = {}

    def fake_from_config(**kwargs):
        captured["plan_kwargs"] = kwargs
        return "postgres-plan"

    def fake_rotate(plan, *, dry_run):
        captured["rotate"] = {"plan": plan, "dry_run": dry_run}
        return SimpleNamespace(
            dry_run=dry_run,
            masked_output=("postgres: ALTER ROLE WITH PASSWORD ***;",),
        )

    monkeypatch.setattr(
        postgres.PostgresCredentialRotationPlan,
        "from_config",
        staticmethod(fake_from_config),
    )
    monkeypatch.setattr(postgres, "rotate_postgres_credentials", fake_rotate)

    postgres.rotate_credentials.body(
        object(),
        new_password="new-secret",
        current_user="old_user",
        current_password="old-secret",
        new_user="app_user",
        databases="fast_domain, fast_domain_dev",
        schemas="public, audit",
    )

    assert captured["plan_kwargs"] == {
        "current_user": "old_user",
        "current_password": "old-secret",
        "new_password": "new-secret",
        "new_user": "app_user",
        "databases": ["fast_domain", "fast_domain_dev"],
        "schemas": ("public", "audit"),
    }
    assert captured["rotate"] == {"plan": "postgres-plan", "dry_run": True}

    output = capsys.readouterr().out
    assert "Dry-run credential rotation plan:" in output
    assert "new-secret" not in output
    assert "old-secret" not in output


def test_postgres_rotate_credentials_execute_flag(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        postgres.PostgresCredentialRotationPlan,
        "from_config",
        staticmethod(lambda **_kwargs: "postgres-plan"),
    )

    def fake_rotate(plan, *, dry_run):
        captured["rotate"] = {"plan": plan, "dry_run": dry_run}
        return SimpleNamespace(dry_run=dry_run, masked_output=())

    monkeypatch.setattr(postgres, "rotate_postgres_credentials", fake_rotate)

    postgres.rotate_credentials.body(
        object(),
        new_password="new-secret",
        execute=True,
    )

    assert captured["rotate"] == {"plan": "postgres-plan", "dry_run": False}


def test_postgres_rotate_credentials_reads_new_password_before_current_password(
    monkeypatch,
):
    captured = {}

    monkeypatch.setattr(
        postgres.PostgresCredentialRotationPlan,
        "from_config",
        staticmethod(lambda **kwargs: captured.update(kwargs) or "postgres-plan"),
    )
    monkeypatch.setattr(
        postgres,
        "rotate_postgres_credentials",
        lambda *_args, **_kwargs: SimpleNamespace(dry_run=True, masked_output=()),
    )
    monkeypatch.setattr("repom.credentials.sys.stdin", StringIO("new-secret\nold-secret\n"))

    postgres.rotate_credentials.body(
        object(),
        new_password_stdin=True,
        current_password_stdin=True,
    )

    assert captured["new_password"] == "new-secret"
    assert captured["current_password"] == "old-secret"


def test_postgres_rotate_credentials_rejects_conflicting_password_sources():
    with pytest.raises(ValueError, match="Only one of"):
        postgres.rotate_credentials.body(
            object(),
            new_password="new-secret",
            new_password_stdin=True,
        )

    with pytest.raises(ValueError, match="Only one of"):
        postgres.rotate_credentials.body(
            object(),
            new_password="new-secret",
            current_password="old-secret",
            current_password_stdin=True,
        )


def test_pgadmin_rotate_password_delegates_to_repom(monkeypatch, capsys):
    captured = {}

    def fake_from_config(**kwargs):
        captured["plan_kwargs"] = kwargs
        return "pgadmin-plan"

    def fake_rotate(plan, *, dry_run):
        captured["rotate"] = {"plan": plan, "dry_run": dry_run}
        return SimpleNamespace(
            dry_run=dry_run,
            masked_output=("docker exec fast_domain_pgadmin ... --password ***",),
        )

    monkeypatch.setattr(
        pgadmin.PgAdminCredentialRotationPlan,
        "from_config",
        staticmethod(fake_from_config),
    )
    monkeypatch.setattr(pgadmin, "rotate_pgadmin_password", fake_rotate)

    pgadmin.rotate_password.body(object(), new_password="new-secret")

    assert captured["plan_kwargs"] == {"new_password": "new-secret"}
    assert captured["rotate"] == {"plan": "pgadmin-plan", "dry_run": True}

    output = capsys.readouterr().out
    assert "Dry-run credential rotation plan:" in output
    assert "new-secret" not in output


def test_pgadmin_rotate_password_rejects_missing_or_empty_password(monkeypatch):
    monkeypatch.setattr("repom.credentials.sys.stdin", StringIO(""))

    with pytest.raises(ValueError, match="--new-password, --new-password-stdin"):
        pgadmin.rotate_password.body(object())

    with pytest.raises(ValueError, match="--new-password must not be empty"):
        pgadmin.rotate_password.body(object(), new_password="")


def test_pgadmin_recreate_volume_requires_execute_and_confirm(monkeypatch, capsys):
    captured = {}

    monkeypatch.setattr(
        pgadmin.PgAdminCredentialRotationPlan,
        "from_config",
        staticmethod(lambda **_kwargs: "pgadmin-plan"),
    )

    def fake_recreate(plan, *, confirm):
        captured["recreate"] = {"plan": plan, "confirm": confirm}
        return SimpleNamespace(
            dry_run=not confirm,
            masked_output=("docker volume rm fast_domain_pgadmin_data",),
        )

    monkeypatch.setattr(pgadmin, "recreate_pgadmin_volume", fake_recreate)

    pgadmin.rotate_password.body(
        object(),
        new_password="new-secret",
        execute=True,
        recreate_volume=True,
        confirm_recreate_volume=False,
    )

    assert captured["recreate"] == {"plan": "pgadmin-plan", "confirm": False}
    assert "PostgreSQL data volume is not removed" in capsys.readouterr().out

    pgadmin.rotate_password.body(
        object(),
        new_password="new-secret",
        execute=True,
        recreate_volume=True,
        confirm_recreate_volume=True,
    )

    assert captured["recreate"] == {"plan": "pgadmin-plan", "confirm": True}


def test_redis_rotate_password_delegates_to_repom(monkeypatch):
    captured = {}

    def fake_rotate_password(**kwargs):
        captured.update(kwargs)
        return "redis-result"

    monkeypatch.setattr("repom.redis.manage.rotate_password", fake_rotate_password)

    result = redis.rotate_password.body(
        object(),
        new_password="new-secret",
        old_password="old-secret",
    )

    assert result == "redis-result"
    assert captured == {
        "new_password": "new-secret",
        "old_password": "old-secret",
        "dry_run": True,
    }


def test_redis_rotate_password_execute_flag(monkeypatch):
    captured = {}

    def fake_rotate_password(**kwargs):
        captured.update(kwargs)

    monkeypatch.setattr("repom.redis.manage.rotate_password", fake_rotate_password)

    redis.rotate_password.body(
        object(),
        new_password="new-secret",
        old_password="old-secret",
        execute=True,
    )

    assert captured["dry_run"] is False


def test_redis_rotate_password_reads_new_password_before_old_password(monkeypatch):
    captured = {}

    def fake_rotate_password(**kwargs):
        captured.update(kwargs)

    monkeypatch.setattr("repom.redis.manage.rotate_password", fake_rotate_password)
    monkeypatch.setattr("repom.credentials.sys.stdin", StringIO("new-secret\nold-secret\n"))

    redis.rotate_password.body(
        object(),
        new_password_stdin=True,
        old_password_stdin=True,
    )

    assert captured["new_password"] == "new-secret"
    assert captured["old_password"] == "old-secret"


def test_redis_rotate_password_execute_without_tty_requires_old_password(monkeypatch):
    def fake_rotate_password(**kwargs):
        raise AssertionError("repom rotate_password must not be called")

    monkeypatch.setattr("repom.redis.manage.rotate_password", fake_rotate_password)
    monkeypatch.setattr("repom.credentials.sys.stdin", StringIO("new-secret\n"))

    with pytest.raises(ValueError, match="--old-password-stdin"):
        redis.rotate_password.body(
            object(),
            new_password_stdin=True,
            execute=True,
        )


def test_redis_rotate_password_dry_run_without_tty_keeps_old_password_unset(
    monkeypatch,
):
    captured = {}

    def fake_rotate_password(**kwargs):
        captured.update(kwargs)

    monkeypatch.setattr("repom.redis.manage.rotate_password", fake_rotate_password)
    monkeypatch.setattr("repom.credentials.sys.stdin", StringIO("new-secret\n"))

    redis.rotate_password.body(object(), new_password_stdin=True)

    assert captured == {
        "new_password": "new-secret",
        "old_password": None,
        "dry_run": True,
    }


def test_redis_rotate_password_rejects_conflicting_password_sources():
    with pytest.raises(ValueError, match="Only one of"):
        redis.rotate_password.body(
            object(),
            new_password="new-secret",
            allow_config_password=True,
        )

    with pytest.raises(ValueError, match="Only one of"):
        redis.rotate_password.body(
            object(),
            new_password="new-secret",
            old_password="old-secret",
            old_password_stdin=True,
        )


@pytest.mark.parametrize(
    ("rotation_task", "kwargs"),
    [
        (postgres.rotate_credentials, {}),
        (pgadmin.rotate_password, {}),
        (redis.rotate_password, {}),
        (postgres.rotate_credentials, {"new_password": ""}),
        (pgadmin.rotate_password, {"new_password": ""}),
        (redis.rotate_password, {"new_password": ""}),
    ],
)
def test_rotation_tasks_reject_missing_or_empty_new_password(
    monkeypatch, rotation_task, kwargs
):
    monkeypatch.setattr("repom.credentials.sys.stdin", StringIO(""))

    with pytest.raises(ValueError):
        rotation_task.body(object(), **kwargs)


def test_credential_rotation_tasks_are_cli_only_and_discoverable():
    tasks = dict(list_tasks_from_packages(["fast_domain.tasks"]))

    for name in (
        "repom.postgres.rotate-credentials",
        "repom.pgadmin.rotate-password",
        "repom.redis.rotate-password",
    ):
        assert name in tasks
        assert tasks[name].should_track is False
        assert tasks[name].api_enabled is False
