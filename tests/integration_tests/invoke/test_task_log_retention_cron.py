from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from fast_domain.arq.invoke_bridge import register_invoke_task_crons
from fast_domain.arq.worker_registry import WorkerRegistry
from fast_domain.config import config
from fast_domain.invoke.manager import TaskLogManager
from fast_domain.invoke.models import TaskLog
from fast_domain.invoke.tasks.task_logs import cleanup_task_logs
from repom.database import _db_manager


@pytest.fixture
def setup_task_logs_table():
    with _db_manager.get_sync_transaction() as session:
        TaskLog.__table__.drop(bind=session.bind, checkfirst=True)
        TaskLog.__table__.create(bind=session.bind, checkfirst=True)
    yield
    with _db_manager.get_sync_transaction() as session:
        TaskLog.__table__.drop(bind=session.bind, checkfirst=True)


def _insert_task_log(*, task_name: str, created_at: datetime, is_running: bool) -> int:
    with TaskLogManager._get_db_session() as session:
        log = TaskLog(
            task_name=task_name,
            error_type="",
            message="seed",
            is_running=is_running,
            pid=1000,
            created_at=created_at,
        )
        session.add(log)
        session.flush()
        return int(log.id)


@pytest.mark.asyncio
async def test_cleanup_task_logs_cron_executes_and_preserves_running_records(
    setup_task_logs_table,
    monkeypatch,
):
    original_days = config.tasks.task_log_retention_days
    config.tasks.task_log_retention_days = 30

    try:
        now = datetime.now(timezone.utc)
        old_finished_id = _insert_task_log(
            task_name="old-finished",
            created_at=now - timedelta(days=31),
            is_running=False,
        )
        old_running_id = _insert_task_log(
            task_name="old-running",
            created_at=now - timedelta(days=31),
            is_running=True,
        )
        recent_id = _insert_task_log(
            task_name="recent",
            created_at=now - timedelta(days=3),
            is_running=False,
        )

        async def run_inline(func, /, *args, **kwargs):
            return func(*args, **kwargs)

        monkeypatch.setattr("fast_domain.arq.invoke_bridge.asyncio.to_thread", run_inline)

        registry = WorkerRegistry()
        register_invoke_task_crons(
            registry,
            tasks=[("task-logs.cleanup-task-logs", cleanup_task_logs)],
        )

        assert len(registry.cron_jobs) == 1
        cron_job = registry.cron_jobs[0]
        assert cron_job.name == "task-logs.cleanup-task-logs"
        assert cron_job.hour == 9
        assert cron_job.minute == 0

        result = await cron_job.func({})

        assert result["status"] == "success"
        assert "deleted_count=1" in result["stdout"]
        assert result["task_log_id"] is not None

        with TaskLogManager._get_db_session() as session:
            assert session.get(TaskLog, old_finished_id) is None
            assert session.get(TaskLog, old_running_id) is not None
            assert session.get(TaskLog, recent_id) is not None

            retention_log = session.get(TaskLog, result["task_log_id"])
            assert retention_log is not None
            assert retention_log.task_name == "task-logs.cleanup-task-logs"
            assert retention_log.is_running is False
            assert "deleted_count=1" in retention_log.message
    finally:
        config.tasks.task_log_retention_days = original_days
