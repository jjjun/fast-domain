"""Invoke トラッキングデコレータの単体テスト"""

import os
from typing import Dict

import pytest
from sqlalchemy.exc import OperationalError

from fast_domain.invoke.decorators import tracked_task
from fast_domain.invoke.models import TaskLog
from repom.database import DatabaseManager


def _reset_task_logs_table(db_manager: DatabaseManager) -> None:
    with db_manager.get_sync_transaction() as session:
        TaskLog.__table__.drop(bind=session.bind, checkfirst=True)
        TaskLog.__table__.create(bind=session.bind, checkfirst=True)


def _get_latest_task_log(db_manager: DatabaseManager) -> Dict[str, object]:
    with db_manager.get_sync_transaction() as session:
        log = session.query(TaskLog).order_by(TaskLog.id.desc()).first()
        if log is None:
            return {}

        return {
            "task_name": log.task_name,
            "error_type": log.error_type,
            "message": log.message,
            "is_running": log.is_running,
            "pid": log.pid,
        }


def test_tracked_task_creates_log_and_marks_completed():
    """正常系: TaskLog の作成と完了フラグ更新"""
    db_manager = DatabaseManager()
    _reset_task_logs_table(db_manager)

    @tracked_task(enable_message_logging=False, check_duplicate=False, task_name="simple-task")
    def sample_task():
        return "done"

    sample_task()

    log = _get_latest_task_log(db_manager)

    assert log["task_name"] == "simple-task"
    assert log["error_type"] == ""
    assert log["message"] == ""
    assert log["is_running"] is False
    assert log["pid"] == os.getpid()


def test_tracked_task_retries_after_operational_error(monkeypatch: pytest.MonkeyPatch):
    """OperationalError 発生時も一貫した TaskLog 初期化を行う"""
    db_manager = DatabaseManager()
    _reset_task_logs_table(db_manager)

    original_get_sync_transaction = DatabaseManager.get_sync_transaction
    call_count = {"value": 0}

    def flaky_get_sync_transaction(self, *args, **kwargs):
        if call_count["value"] == 0:
            call_count["value"] += 1
            raise OperationalError("forced error", None, None)
        return original_get_sync_transaction(self, *args, **kwargs)

    monkeypatch.setattr(DatabaseManager, "get_sync_transaction", flaky_get_sync_transaction)

    @tracked_task(enable_message_logging=False, check_duplicate=False, task_name="retry-task")
    def sample_task():
        return "done"

    sample_task()

    log = _get_latest_task_log(db_manager)

    assert call_count["value"] == 1
    assert log["task_name"] == "retry-task"
    assert log["error_type"] == ""
    assert log["message"] == ""
    assert log["is_running"] is False
    assert log["pid"] == os.getpid()
