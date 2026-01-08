"""Invoke トラッキングデコレータの単体テスト"""

import os
import sys
from typing import Dict

import pytest
from sqlalchemy.exc import OperationalError

from fast_domain.invoke.decorators import TaskAlreadyRunningError, tracked_task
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
            "option_json": log.option_json,
        }


def _get_task_logs_count(db_manager: DatabaseManager) -> int:
    with db_manager.get_sync_transaction() as session:
        return session.query(TaskLog).count()


def test_tracked_task_creates_log_and_marks_completed():
    """正常系: TaskLog の作成と完了フラグ更新"""
    db_manager = DatabaseManager()
    _reset_task_logs_table(db_manager)

    @tracked_task(enable_message_logging=False, check_duplicate=False)
    def sample_task():
        return "done"

    sample_task()

    log = _get_latest_task_log(db_manager)

    # タスク名は "test_invoke_decorators.sample_task" になる
    assert log["task_name"] == "test_invoke_decorators.sample_task"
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

    @tracked_task(enable_message_logging=False, check_duplicate=False)
    def retry_task():
        return "done"

    retry_task()

    log = _get_latest_task_log(db_manager)

    assert call_count["value"] == 1
    assert log["task_name"] == "test_invoke_decorators.retry_task"
    assert log["error_type"] == ""
    assert log["message"] == ""
    assert log["is_running"] is False
    assert log["pid"] == os.getpid()


def test_tracked_task_blocks_without_psutil(monkeypatch: pytest.MonkeyPatch):
    """psutil が無い場合は is_running=True の直近レコードでブロックする"""
    db_manager = DatabaseManager()
    _reset_task_logs_table(db_manager)

    with db_manager.get_sync_transaction() as session:
        session.add(
            TaskLog(
                task_name="test_invoke_decorators.blocked_task",
                error_type="",
                message="",
                is_running=True,
                pid=99999,
            )
        )

    monkeypatch.setattr("fast_domain.invoke.decorators.psutil", None)

    @tracked_task(enable_message_logging=False)
    def blocked_task():
        return "done"

    with pytest.raises(TaskAlreadyRunningError):
        blocked_task()

    # ログは追加されていない
    assert _get_task_logs_count(db_manager) == 1


def test_tracked_task_can_opt_out_of_psutil_block(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture):
    """block_without_psutil=False なら警告の上で実行を許可する"""
    db_manager = DatabaseManager()
    _reset_task_logs_table(db_manager)

    with db_manager.get_sync_transaction() as session:
        session.add(
            TaskLog(
                task_name="test_invoke_decorators.opt_out_task",
                error_type="",
                message="",
                is_running=True,
                pid=88888,
            )
        )

    monkeypatch.setattr("fast_domain.invoke.decorators.psutil", None)

    @tracked_task(
        enable_message_logging=False,
        block_without_psutil=False,
    )
    def opt_out_task():
        return "done"

    with caplog.at_level("WARNING"):
        opt_out_task()

    log = _get_latest_task_log(db_manager)

    assert _get_task_logs_count(db_manager) == 2
    assert log["task_name"] == "test_invoke_decorators.opt_out_task"
    assert log["is_running"] is False
    assert log["pid"] == os.getpid()
    assert any("psutil not installed" in record.message for record in caplog.records)


def test_tracked_task_logs_stdout_and_stderr_on_success(capsys: pytest.CaptureFixture[str]):
    """標準出力と標準エラーを message にまとめて保存する"""
    db_manager = DatabaseManager()
    _reset_task_logs_table(db_manager)

    @tracked_task(enable_message_logging=True, check_duplicate=False)
    def capture_io_task():
        print("stdout line")
        sys.stderr.write("stderr line\n")
        return "done"

    capture_io_task()

    log = _get_latest_task_log(db_manager)
    captured = log["message"]

    assert log["task_name"] == "test_invoke_decorators.capture_io_task"
    assert log["error_type"] == ""
    assert "stdout line" in captured
    assert "stderr line" in captured
    # 標準出力/エラーはコンソールにも流れる
    out, err = capsys.readouterr()
    assert "stdout line" in out
    assert "stderr line" in err


def test_tracked_task_records_output_and_traceback_on_error():
    """例外時は出力を message に保持し、トレースバックは別フィールドに保存する"""
    db_manager = DatabaseManager()
    _reset_task_logs_table(db_manager)

    @tracked_task(enable_message_logging=True, check_duplicate=False)
    def error_io_task():
        print("before failure")
        sys.stderr.write("stderr before failure\n")
        raise ValueError("boom")

    with pytest.raises(ValueError):
        error_io_task()

    log = _get_latest_task_log(db_manager)
    option_json = log["option_json"] or {}
    traceback_message = option_json.get("traceback", "")

    assert log["task_name"] == "test_invoke_decorators.error_io_task"
    assert log["error_type"] == "ValueError"
    assert "before failure" in log["message"]
    assert "stderr before failure" in log["message"]
    # message にはトレースバックを混ぜず、traceback フィールドに分離する
    assert "ValueError" not in log["message"]
    assert "ValueError: boom" in traceback_message
