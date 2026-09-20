"""Unit coverage for the fail-closed remote ownership service boundary."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from fast_domain.invoke.manager import TaskLogManager
from fast_domain.invoke.models import TaskLog, TaskStatus
from fast_domain.invoke.remote_resources import (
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
