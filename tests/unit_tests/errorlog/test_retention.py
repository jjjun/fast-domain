from __future__ import annotations

from datetime import datetime, timedelta, timezone

from repom.database import get_reusable_sync_transaction

from fast_domain.config import config
from fast_domain.errorlog.models import ErrorLog
from fast_domain.errorlog.tasks.tasks import (
    _cleanup_error_logs,
    cleanup_error_logs,
)
from fast_domain.invoke.loader import list_tasks_from_packages
from tests.support.invoke import make_error_log


def _insert_error_log(created_at: datetime) -> int:
    with get_reusable_sync_transaction() as session:
        error_log = make_error_log()
        error_log.created_at = created_at
        session.add(error_log)
        session.flush()
        return int(error_log.id)


def _get_error_log_ids() -> list[int]:
    with get_reusable_sync_transaction() as session:
        return [
            log.id
            for log in session.query(ErrorLog).order_by(ErrorLog.id.asc()).all()
        ]


def test_cleanup_error_logs_deletes_rows_older_than_configured_retention(
    clean_error_logs, monkeypatch
):
    monkeypatch.setattr(config.errorlog, "retention_days", 7)
    now = datetime.now(timezone.utc)
    old_id = _insert_error_log(now - timedelta(days=8))
    recent_id = _insert_error_log(now - timedelta(days=3))

    result = _cleanup_error_logs()

    assert result["enabled"] is True
    assert result["retention_days"] == 7
    assert result["deleted_count"] == 1
    assert _get_error_log_ids() == [recent_id]
    assert old_id not in _get_error_log_ids()


def test_cleanup_error_logs_does_nothing_when_retention_is_off(
    clean_error_logs, monkeypatch
):
    monkeypatch.setattr(config.errorlog, "retention_days", None)
    old_id = _insert_error_log(datetime.now(timezone.utc) - timedelta(days=365))

    result = _cleanup_error_logs()

    assert result == {"enabled": False, "deleted_count": 0, "retention_days": None}
    assert _get_error_log_ids() == [old_id]


def test_cleanup_error_logs_declares_daily_cron_metadata():
    assert cleanup_error_logs.should_track is True
    assert cleanup_error_logs.api_enabled is True
    assert cleanup_error_logs.arq_cron == {"hour": 12, "minute": 7}


def test_errorlog_feature_resolves_cleanup_task_package(monkeypatch):
    monkeypatch.setattr(config.errorlog, "enable", True)

    assert "fast_domain.errorlog.tasks" in config.get_task_packages()
    task_names = {
        name for name, _task in list_tasks_from_packages(["fast_domain.errorlog.tasks"])
    }
    assert "tasks.cleanup-error-logs" in task_names
