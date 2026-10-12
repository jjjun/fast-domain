"""Unit coverage for the fail-closed remote ownership service boundary."""

import json
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from fast_domain.invoke import remote_resources
from fast_domain.invoke.manager import TaskLogManager
from fast_domain.invoke.models import RemoteResourceOwnership, TaskLog, TaskStatus
from fast_domain.invoke.remote_resources import (
    RemoteResourceClaim,
    RemoteResourceOwnershipError,
    RemoteResourceOwnershipService,
)
from fast_domain.invoke.tracking import execute_with_task_log


def test_remote_fail_closed_rejects_sqlite_before_creating_an_owner():
    engine = create_engine("sqlite://")
    session = sessionmaker(bind=engine)()

    with pytest.raises(RemoteResourceOwnershipError, match="requires PostgreSQL"):
        RemoteResourceOwnershipService(session).acquire(["remote-browser"])


def test_finalize_works_with_task_log_only_schema(monkeypatch):
    engine = create_engine("sqlite://")
    TaskLog.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)

    from contextlib import contextmanager

    @contextmanager
    def transaction():
        session = session_factory()
        try:
            yield session
            session.commit()
        finally:
            session.close()

    monkeypatch.setattr(TaskLogManager, "_get_db_session", staticmethod(transaction))
    manager = TaskLogManager({"check_duplicate": False})

    task_log_id = manager.create("ordinary")
    manager.finalize(task_log_id)

    with session_factory() as session:
        assert session.get(TaskLog, task_log_id).status == TaskStatus.success.value


def test_existing_ineligible_task_log_never_runs_body():
    class Manager:
        max_stored_message_chars = 100

        def mark_running(self, task_log_id):
            return False

    called = False

    def body():
        nonlocal called
        called = True

    with pytest.raises(RuntimeError, match="no longer eligible"):
        execute_with_task_log(
            task_name="remote",
            task_callable=body,
            task_log_manager=Manager(),
            should_track=True,
            tee=False,
            task_log_id=1,
        )
    assert called is False


@pytest.mark.parametrize("keys", ["bare-string", [""], [" space"], [None], [1]])
def test_programmatic_acquire_rejects_invalid_keys(keys):
    with pytest.raises(ValueError, match="resource_keys"):
        RemoteResourceOwnershipService(None).acquire(keys)


@pytest.fixture
def ownership_engine():
    engine = create_engine("sqlite://")
    TaskLog.__table__.create(engine)
    RemoteResourceOwnership.__table__.create(engine)
    yield engine
    engine.dispose()


def _seed_held_ownership(engine, *, option_json, status="running"):
    """Insert a TaskLog with a held ownership row, as create() leaves them."""
    with Session(engine) as session, session.begin():
        log = TaskLog(
            task_name="remote",
            status=status,
            option_json={"resource_policy": "remote_fail_closed", **option_json},
            resource_keys=["k"],
        )
        session.add(log)
        session.flush()
        session.add(
            RemoteResourceOwnership(
                resource_key="k",
                policy="remote_fail_closed",
                status="held",
                token="t",
                host_id="host",
                pid=1,
                task_log_id=log.id,
                acquired_at=datetime.now(timezone.utc),
                quarantine_reason="",
            )
        )
        return log.id


def _ownership_status(engine):
    with Session(engine) as session:
        return session.scalar(select(RemoteResourceOwnership.status))


def _seed_active_resource(
    engine,
    *,
    resource_key,
    owner_status="held",
    task_log_status="running",
    host_id="remote-host",
    task_name="remote",
    started_at=None,
    origin=None,
):
    acquired_at = started_at or datetime.now(timezone.utc)
    option_json = {"execution_origin": origin} if origin else {}
    with Session(engine) as session, session.begin():
        log = TaskLog(
            task_name=task_name,
            status=task_log_status,
            option_json=option_json,
            pid=456,
            started_at=started_at,
            created_at=acquired_at,
        )
        session.add(log)
        session.flush()
        session.add(
            RemoteResourceOwnership(
                resource_key=resource_key,
                policy="remote_fail_closed",
                status=owner_status,
                token="recovery-secret",
                host_id=host_id,
                pid=456,
                task_log_id=log.id,
                acquired_at=acquired_at,
                quarantine_reason="operator check" if owner_status == "quarantined" else "",
            )
        )


def test_list_active_includes_held_and_quarantined_without_tokens(
    monkeypatch, ownership_engine
):
    _seed_active_resource(ownership_engine, resource_key="held")
    _seed_active_resource(
        ownership_engine,
        resource_key="quarantined",
        owner_status="quarantined",
    )
    monkeypatch.setattr(
        "fast_domain.invoke.tasks.tasks.get_declared_task_timeouts", lambda: {}
    )

    with Session(ownership_engine) as session:
        rows = RemoteResourceOwnershipService(session).list_active()
        held_rows = RemoteResourceOwnershipService(session).list_active(
            include_quarantined=False
        )

    assert [row["resource_key"] for row in rows] == ["held", "quarantined"]
    assert [row["resource_key"] for row in held_rows] == ["held"]
    assert all("token" not in row for row in rows)


def test_list_active_reports_terminal_task_log(monkeypatch, ownership_engine):
    _seed_active_resource(
        ownership_engine,
        resource_key="terminal",
        task_log_status=TaskStatus.success.value,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.tasks.tasks.get_declared_task_timeouts", lambda: {}
    )

    with Session(ownership_engine) as session:
        row = RemoteResourceOwnershipService(session).list_active()[0]

    assert row["task_log_terminal"] is True
    assert row["stale_reasons"] == ["task_log_terminal"]


def test_list_active_reports_missing_same_host_process(monkeypatch, ownership_engine):
    _seed_active_resource(
        ownership_engine,
        resource_key="missing-process",
        host_id="local-host",
    )
    monkeypatch.setattr(remote_resources, "_host_id", lambda: "local-host")

    def missing_process(pid):
        raise remote_resources.psutil.NoSuchProcess(pid)

    monkeypatch.setattr(
        remote_resources.psutil,
        "Process",
        missing_process,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.tasks.tasks.get_declared_task_timeouts", lambda: {}
    )

    with Session(ownership_engine) as session:
        row = RemoteResourceOwnershipService(session).list_active()[0]

    assert row["owner_process_missing"] is True
    assert "owner_process_missing" in row["stale_reasons"]


def test_list_active_reports_age_beyond_declared_origin_timeout(
    monkeypatch, ownership_engine
):
    started_at = datetime.now(timezone.utc) - timedelta(hours=2)
    _seed_active_resource(
        ownership_engine,
        resource_key="overdue",
        task_name="scheduled.task",
        started_at=started_at,
        origin="arq_cron",
    )
    monkeypatch.setattr(
        "fast_domain.invoke.tasks.tasks.get_declared_task_timeouts",
        lambda: {"scheduled.task": {"arq_cron": 60.0}},
    )

    with Session(ownership_engine) as session:
        row = RemoteResourceOwnershipService(session).list_active()[0]

    assert row["origin"] == "arq_cron"
    assert row["timeout_seconds"] == 60.0
    assert row["age_exceeded"] is True
    assert "age_exceeded" in row["stale_reasons"]


def test_remote_fail_closed_log_persists_resource_keys_without_tokens(
    monkeypatch, no_autoflush_manager, ownership_engine
):
    monkeypatch.setattr(
        RemoteResourceOwnershipService,
        "_acquire_locked",
        lambda service, keys, **kwargs: tuple(
            RemoteResourceClaim(key, "ownership-token") for key in keys
        ),
    )

    task_log_id = no_autoflush_manager.create(
        "remote", resource_keys=("k",), resource_policy="remote_fail_closed"
    )

    with Session(ownership_engine) as session:
        option_json = session.get(TaskLog, task_log_id).option_json

    assert option_json["resource_claims"] == ["k"]
    assert "ownership-token" not in json.dumps(option_json)


def test_release_then_quarantine_task_log_keeps_release_without_autoflush(
    ownership_engine,
):
    task_log_id = _seed_held_ownership(
        ownership_engine, option_json={"execution_claimed": True}
    )

    with Session(ownership_engine, autoflush=False) as session, session.begin():
        service = RemoteResourceOwnershipService(session)
        assert service.release(RemoteResourceClaim("k", "t")) is True
        service.quarantine_task_log(task_log_id, "must not apply")

    assert _ownership_status(ownership_engine) == "released"


def test_quarantine_task_log_persists_without_autoflush(ownership_engine):
    task_log_id = _seed_held_ownership(ownership_engine, option_json={})

    with Session(ownership_engine, autoflush=False) as session, session.begin():
        RemoteResourceOwnershipService(session).quarantine_task_log(
            task_log_id, "left held"
        )
        assert (
            session.execute(
                select(RemoteResourceOwnership.status).execution_options(
                    populate_existing=True
                )
            ).scalar_one()
            == "quarantined"
        )


@pytest.fixture
def no_autoflush_manager(monkeypatch, ownership_engine):
    @contextmanager
    def transaction():
        with Session(ownership_engine, autoflush=False) as session, session.begin():
            yield session

    monkeypatch.setattr(TaskLogManager, "_get_db_session", staticmethod(transaction))
    return TaskLogManager({"check_duplicate": False})


@pytest.mark.parametrize(
    ("option_json", "acknowledged", "status", "expected"),
    [
        ({"execution_claimed": True}, True, None, "released"),
        ({"execution_claimed": False}, False, None, "released"),
        ({"execution_claimed": True}, False, None, "quarantined"),
        ({"execution_claimed": True}, True, "error", "quarantined"),
    ],
)
def test_finalize_remote_ownership_without_autoflush(
    no_autoflush_manager,
    ownership_engine,
    option_json,
    acknowledged,
    status,
    expected,
):
    claims = {"resource_claims": ["k"]}
    task_log_id = _seed_held_ownership(
        ownership_engine, option_json={**option_json, **claims}
    )

    no_autoflush_manager.finalize(
        task_log_id, status=status, remote_acknowledged_completion=acknowledged
    )

    assert _ownership_status(ownership_engine) == expected


@pytest.mark.parametrize(
    ("option_json", "expected"),
    [
        ({"execution_claimed": False}, "released"),
        ({"execution_claimed": True}, "quarantined"),
    ],
)
def test_stale_remote_log_finalization_without_autoflush(
    ownership_engine, option_json, expected
):
    task_log_id = _seed_held_ownership(
        ownership_engine,
        option_json={**option_json, "resource_claims": ["k"]},
        status="queued",
    )

    def mark_error(log):
        log.status = TaskStatus.error.value

    with Session(ownership_engine, autoflush=False) as session, session.begin():
        TaskLogManager._mark_stale_remote_fail_closed_log(
            session, task_log_id, "queued", mark_error
        )

    assert _ownership_status(ownership_engine) == expected
    with Session(ownership_engine) as session:
        assert session.get(TaskLog, task_log_id).status == TaskStatus.error.value
