from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from repom.database import _db_manager

from fast_domain.arq.worker_builder import build_registry
from fast_domain.config import config
from fast_domain.invoke.manager import TaskLogManager
from fast_domain.invoke.models import TaskLog, TaskStatus
from fast_domain.invoke.service import execute_task_object


@pytest.fixture
def setup_task_logs_table():
    with _db_manager.get_sync_transaction() as session:
        TaskLog.__table__.drop(bind=session.bind, checkfirst=True)
        TaskLog.__table__.create(bind=session.bind, checkfirst=True)
    yield
    with _db_manager.get_sync_transaction() as session:
        TaskLog.__table__.drop(bind=session.bind, checkfirst=True)


def _insert_task_log(*, task_name: str, created_at: datetime, status: str) -> int:
    with TaskLogManager._get_db_session() as session:
        log = TaskLog(
            task_name=task_name,
            error_type="",
            message="seed",
            status=status,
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
            status=TaskStatus.success.value,
        )
        old_running_id = _insert_task_log(
            task_name="old-running",
            created_at=now - timedelta(days=31),
            status=TaskStatus.running.value,
        )
        recent_id = _insert_task_log(
            task_name="recent",
            created_at=now - timedelta(days=3),
            status=TaskStatus.success.value,
        )

        async def run_inline(
            task_obj,
            *,
            task_name,
            kwargs,
            require_api_enabled,
            tracking_mode,
            task_log_id=None,
            task_log_option_json=None,
        ):
            return execute_task_object(
                task_obj,
                task_name=task_name,
                kwargs=kwargs,
                require_api_enabled=require_api_enabled,
                tracking_mode=tracking_mode,
                task_log_id=task_log_id,
                task_log_option_json=task_log_option_json,
            )

        monkeypatch.setattr(
            "fast_domain.arq.invoke_bridge.execute_task_in_subprocess",
            run_inline,
        )

        registry = build_registry(
            module_names=[],
            task_package_names=["fast_domain.invoke.tasks"],
        )

        assert len(registry.cron_jobs) == 1
        cron_job = registry.cron_jobs[0]
        assert cron_job.name == "tasks.cleanup-task-logs"
        assert cron_job.hour == 12
        assert cron_job.minute == 6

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
            assert retention_log.task_name == "tasks.cleanup-task-logs"
            assert retention_log.status == TaskStatus.success.value
            assert "deleted_count=1" in retention_log.message
    finally:
        config.tasks.task_log_retention_days = original_days
