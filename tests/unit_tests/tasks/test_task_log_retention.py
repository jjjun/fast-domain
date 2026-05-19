from __future__ import annotations

from datetime import datetime, timedelta, timezone

from repom.database import get_reusable_sync_transaction

from fast_domain.config import config
from fast_domain.invoke.models import TaskLog, TaskStatus
from fast_domain.invoke.tasks.tasks import _cleanup_task_logs, cleanup_task_logs


def _reset_task_logs_table() -> None:
    with get_reusable_sync_transaction() as session:
        TaskLog.__table__.drop(bind=session.bind, checkfirst=True)
        TaskLog.__table__.create(bind=session.bind, checkfirst=True)


def _insert_task_log(
    *,
    task_name: str,
    created_at: datetime,
    status: str,
) -> int:
    with get_reusable_sync_transaction() as session:
        log = TaskLog(
            task_name=task_name,
            status=status,
            error_type="",
            message="",
            pid=1000,
            created_at=created_at,
        )
        session.add(log)
        session.flush()
        return int(log.id)


def _get_remaining_task_names() -> list[str]:
    with get_reusable_sync_transaction() as session:
        logs = session.query(TaskLog).order_by(TaskLog.id.asc()).all()
        return [log.task_name for log in logs]


def test_cleanup_task_logs_uses_config_retention_days_and_excludes_running_by_default():
    _reset_task_logs_table()

    original_days = config.tasks.task_log_retention_days
    config.tasks.task_log_retention_days = 30

    try:
        now = datetime.now(timezone.utc)
        _insert_task_log(
            task_name="old-finished",
            created_at=now - timedelta(days=31),
            status=TaskStatus.success.value,
        )
        _insert_task_log(
            task_name="old-running",
            created_at=now - timedelta(days=31),
            status=TaskStatus.running.value,
        )
        _insert_task_log(
            task_name="recent-finished",
            created_at=now - timedelta(days=5),
            status=TaskStatus.success.value,
        )

        result = _cleanup_task_logs()

        assert result["retention_days"] == 30
        assert result["include_running"] is False
        assert result["deleted_count"] == 1
        assert _get_remaining_task_names() == ["old-running", "recent-finished"]
    finally:
        config.tasks.task_log_retention_days = original_days


def test_cleanup_task_logs_allows_cli_override_for_retention_and_include_running():
    _reset_task_logs_table()

    original_days = config.tasks.task_log_retention_days
    config.tasks.task_log_retention_days = 30

    try:
        now = datetime.now(timezone.utc)
        _insert_task_log(
            task_name="old-finished",
            created_at=now - timedelta(days=20),
            status=TaskStatus.success.value,
        )
        _insert_task_log(
            task_name="old-running",
            created_at=now - timedelta(days=20),
            status=TaskStatus.running.value,
        )
        _insert_task_log(
            task_name="recent-finished",
            created_at=now - timedelta(days=10),
            status=TaskStatus.success.value,
        )

        result = _cleanup_task_logs(retention_days=15, include_running=True)

        assert result["retention_days"] == 15
        assert result["include_running"] is True
        assert result["deleted_count"] == 2
        assert _get_remaining_task_names() == ["recent-finished"]
    finally:
        config.tasks.task_log_retention_days = original_days


def test_cleanup_task_logs_declares_noon_six_cron_metadata():
    assert cleanup_task_logs.should_track is True
    assert cleanup_task_logs.api_enabled is True
    assert cleanup_task_logs.arq_cron == {"hour": 12, "minute": 6}
