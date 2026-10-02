from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest
from repom.database import get_reusable_sync_transaction

from fast_domain.config import config
from fast_domain.invoke.models import TaskLog, TaskStatus
from fast_domain.invoke.tasks.tasks import (
    _cleanup_task_logs,
    cleanup_task_logs,
    reconcile_stale_task_logs,
)
from tests.support.invoke import insert_task_log

pytestmark = pytest.mark.usefixtures("clean_task_logs")


def _get_remaining_task_names() -> list[str]:
    with get_reusable_sync_transaction() as session:
        logs = session.query(TaskLog).order_by(TaskLog.id.asc()).all()
        return [log.task_name for log in logs]


def test_cleanup_task_logs_uses_config_retention_days_and_excludes_running_by_default(monkeypatch):
    monkeypatch.setattr(config.tasks, "task_log_retention_days", 30)
    now = datetime.now(timezone.utc)
    insert_task_log(
        task_name="old-finished",
        created_at=now - timedelta(days=31),
        status=TaskStatus.success.value,
    )
    insert_task_log(
        task_name="old-running",
        created_at=now - timedelta(days=31),
        status=TaskStatus.running.value,
    )
    insert_task_log(
        task_name="recent-finished",
        created_at=now - timedelta(days=5),
        status=TaskStatus.success.value,
    )

    result = _cleanup_task_logs()

    assert result["retention_days"] == 30
    assert result["include_running"] is False
    assert result["deleted_count"] == 1
    assert _get_remaining_task_names() == ["old-running", "recent-finished"]


def test_cleanup_task_logs_allows_cli_override_for_retention_and_include_running(monkeypatch):
    monkeypatch.setattr(config.tasks, "task_log_retention_days", 30)
    now = datetime.now(timezone.utc)
    insert_task_log(
        task_name="old-finished",
        created_at=now - timedelta(days=20),
        status=TaskStatus.success.value,
    )
    insert_task_log(
        task_name="old-running",
        created_at=now - timedelta(days=20),
        status=TaskStatus.running.value,
    )
    insert_task_log(
        task_name="recent-finished",
        created_at=now - timedelta(days=10),
        status=TaskStatus.success.value,
    )

    result = _cleanup_task_logs(retention_days=15, include_running=True)

    assert result["retention_days"] == 15
    assert result["include_running"] is True
    assert result["deleted_count"] == 2
    assert _get_remaining_task_names() == ["recent-finished"]


def test_cleanup_task_logs_declares_noon_six_cron_metadata():
    assert cleanup_task_logs.should_track is True
    assert cleanup_task_logs.api_enabled is True
    assert cleanup_task_logs.arq_cron == {"hour": 12, "minute": 6}


def test_reconcile_stale_task_logs_is_not_statically_registered_as_a_cron_task():
    assert reconcile_stale_task_logs.should_track is False
    assert reconcile_stale_task_logs.arq_cron is None


def test_reconcile_stale_task_logs_scans_when_enabled(monkeypatch):
    scan = Mock(return_value={"active-task"})
    monkeypatch.setattr(
        "fast_domain.invoke.tasks.tasks.TaskLogManager.get_running_task_names",
        scan,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.tasks.tasks._get_declared_task_timeouts",
        lambda: {"active-task": 300.0},
    )
    monkeypatch.setattr(config.tasks, "enable_stale_task_reconciliation", True)
    monkeypatch.setattr(config.tasks, "stale_task_timeout_grace_seconds", 90.0)
    result = reconcile_stale_task_logs.body(None)

    assert result == {"enabled": True, "running_task_names": ["active-task"]}
    scan.assert_called_once_with(
        task_timeouts={"active-task": 300.0},
        stale_timeout_grace_seconds=90.0,
    )
