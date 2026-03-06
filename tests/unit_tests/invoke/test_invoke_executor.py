"""Invoke TrackedExecutor の単体テスト"""

import os
import sys
from typing import Dict
from unittest.mock import Mock, MagicMock

import pytest
from invoke import Collection, Task, Context

from fast_domain.invoke.executor import TrackedExecutor, TaskAlreadyRunningError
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


def test_executor_creates_task_log():
    """Executor がタスク実行時に TaskLog を作成する"""
    from fast_domain.invoke import task
    
    db_manager = DatabaseManager()
    _reset_task_logs_table(db_manager)

    # Mock config
    config = Mock()
    config.tasks = Mock()
    config.tasks.enable_message_logging = False
    config.tasks.check_duplicate = False
    config.tasks.block_without_psutil = True

    # Create task with track=True using @task decorator
    @task(track=True)
    def sample_task(ctx):
        return "done"

    collection = Collection()
    collection.add_task(sample_task, name="sample-task")
    collection._fast_domain_config = config

    # Create executor and context
    executor = TrackedExecutor(collection)
    context = Context(config=config)

    # Execute task - invoke expects variadic args: ('task_name', task_kwargs_dict)
    executor.execute(("sample-task", {}))

    # Verify
    log = _get_latest_task_log(db_manager)
    assert log["task_name"] == "sample-task"  # called_as preserves original name
    assert log["error_type"] == ""
    assert log["is_running"] is False
    assert log["pid"] == os.getpid()


def test_executor_captures_output():
    """Executor が標準出力をキャプチャする"""
    from fast_domain.invoke import task
    
    db_manager = DatabaseManager()
    _reset_task_logs_table(db_manager)

    # Mock config with message logging enabled
    config = Mock()
    config.tasks = Mock()
    config.tasks.enable_message_logging = True
    config.tasks.check_duplicate = False
    config.tasks.block_without_psutil = True

    # Create task that prints with track=True
    @task(track=True)
    def print_task(ctx):
        print("stdout line")
        sys.stderr.write("stderr line\n")
        return "done"

    collection = Collection()
    collection.add_task(print_task, name="print-task")
    collection._fast_domain_config = config

    # Create executor and context
    executor = TrackedExecutor(collection)
    context = Context(config=config)

    # Execute task
    executor.execute(("print-task", {}))

    # Verify
    log = _get_latest_task_log(db_manager)
    assert "stdout line" in log["message"]
    assert "stderr line" in log["message"]


def test_executor_records_error():
    """Executor がエラー情報を記録する"""
    from fast_domain.invoke import task
    
    db_manager = DatabaseManager()
    _reset_task_logs_table(db_manager)

    # Mock config
    config = Mock()
    config.tasks = Mock()
    config.tasks.enable_message_logging = True
    config.tasks.check_duplicate = False
    config.tasks.block_without_psutil = True

    # Create task that fails with track=True
    @task(track=True)
    def failing_task(ctx):
        print("before failure")
        raise ValueError("boom")

    collection = Collection()
    collection.add_task(failing_task, name="failing-task")
    collection._fast_domain_config = config

    # Create executor and context
    executor = TrackedExecutor(collection)
    context = Context(config=config)

    # Execute task (should raise)
    with pytest.raises(ValueError):
        executor.execute(("failing-task", {}))

    # Verify
    log = _get_latest_task_log(db_manager)
    assert log["task_name"] == "failing-task"  # called_as preserves original name
    assert log["error_type"] == "ValueError"
    assert "before failure" in log["message"]
    assert "ValueError: boom" in log["option_json"]["traceback"]
    assert log["is_running"] is False


def test_executor_blocks_duplicate_with_psutil():
    """Executor が psutil で重複実行をブロックする"""
    db_manager = DatabaseManager()
    _reset_task_logs_table(db_manager)

    # Create existing running task
    with db_manager.get_sync_transaction() as session:
        session.add(
            TaskLog(
                task_name="duplicate-task",  # called_as preserves original name
                error_type="",
                message="",
                is_running=True,
                pid=os.getpid(),  # Current process
            )
        )

    # Mock config
    config = Mock()
    config.tasks = Mock()
    config.tasks.enable_message_logging = False
    config.tasks.check_duplicate = True
    config.tasks.block_without_psutil = True

    # Create task with track=True
    from fast_domain.invoke import task
    
    @task(track=True)
    def duplicate_task(ctx):
        return "done"

    collection = Collection()
    collection.add_task(duplicate_task, name="duplicate-task")
    collection._fast_domain_config = config

    # Create executor and context
    executor = TrackedExecutor(collection)
    context = Context(config=config)

    # Execute should raise
    with pytest.raises(TaskAlreadyRunningError):
        executor.execute(("duplicate-task", {}))

    # Log count should still be 1
    assert _get_task_logs_count(db_manager) == 1


def test_executor_blocks_without_psutil(monkeypatch: pytest.MonkeyPatch):
    """psutil なしで is_running=True をブロックする"""
    db_manager = DatabaseManager()
    _reset_task_logs_table(db_manager)

    # Create existing running task
    with db_manager.get_sync_transaction() as session:
        session.add(
            TaskLog(
                task_name="blocked-task",  # called_as preserves original name
                error_type="",
                message="",
                is_running=True,
                pid=99999,
            )
        )

    # Disable psutil
    monkeypatch.setattr("fast_domain.invoke.executor.psutil", None)

    # Mock config
    config = Mock()
    config.tasks = Mock()
    config.tasks.enable_message_logging = False
    config.tasks.check_duplicate = True
    config.tasks.block_without_psutil = True

    # Create task with track=True
    from fast_domain.invoke import task
    
    @task(track=True)
    def blocked_task(ctx):
        return "done"

    collection = Collection()
    collection.add_task(blocked_task, name="blocked-task")
    collection._fast_domain_config = config

    # Create executor and context
    executor = TrackedExecutor(collection)
    context = Context(config=config)

    # Execute should raise
    with pytest.raises(TaskAlreadyRunningError):
        executor.execute(("blocked-task", {}))

    # Log count should still be 1
    assert _get_task_logs_count(db_manager) == 1


def test_executor_allows_without_psutil_when_configured(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture):
    """block_without_psutil=False なら警告の上で実行を許可する"""
    db_manager = DatabaseManager()
    _reset_task_logs_table(db_manager)

    # Create existing running task
    with db_manager.get_sync_transaction() as session:
        session.add(
            TaskLog(
                task_name="opt-out-task",  # called_as preserves original name
                error_type="",
                message="",
                is_running=True,
                pid=88888,
            )
        )

    # Disable psutil
    monkeypatch.setattr("fast_domain.invoke.executor.psutil", None)

    # Mock config with block_without_psutil=False
    config = Mock()
    config.tasks = Mock()
    config.tasks.enable_message_logging = False
    config.tasks.check_duplicate = True
    config.tasks.block_without_psutil = False

    # Create task with track=True
    from fast_domain.invoke import task
    
    @task(track=True)
    def opt_out_task(ctx):
        return "done"

    collection = Collection()
    collection.add_task(opt_out_task, name="opt-out-task")
    collection._fast_domain_config = config

    # Create executor and context
    executor = TrackedExecutor(collection)
    context = Context(config=config)

    # Execute with warning
    with caplog.at_level("WARNING"):
        executor.execute(("opt-out-task", {}))

    # Verify
    log = _get_latest_task_log(db_manager)
    assert log["task_name"] == "opt-out-task"  # called_as preserves original name
    assert log["is_running"] is False
    assert log["pid"] == os.getpid()
    assert _get_task_logs_count(db_manager) == 2
    assert any("psutil not installed" in record.message for record in caplog.records)


def test_executor_with_no_config():
    """Config なしでもデフォルト値で動作する"""
    db_manager = DatabaseManager()
    _reset_task_logs_table(db_manager)

    # Create task with track=True
    from fast_domain.invoke import task
    
    @task(track=True)
    def no_config_task(ctx):
        return "done"

    collection = Collection()
    collection.add_task(no_config_task, name="no-config-task")

    # Create executor without config
    executor = TrackedExecutor(collection, config=None)

    # Verify default values
    assert executor.enable_message_logging is True
    assert executor.check_duplicate is True
    assert executor.block_without_psutil is True

    # Execute task
    context = Context()
    executor.execute(("no-config-task", {}))

    # Verify
    log = _get_latest_task_log(db_manager)
    assert log["task_name"] == "no-config-task"  # called_as preserves original name
    assert log["is_running"] is False


def test_executor_marks_is_running_false_on_error():
    """エラー時も is_running を False にマークする"""
    db_manager = DatabaseManager()
    _reset_task_logs_table(db_manager)

    # Mock config
    config = Mock()
    config.tasks = Mock()
    config.tasks.enable_message_logging = False
    config.tasks.check_duplicate = False
    config.tasks.block_without_psutil = True

    # Create task that fails with track=True
    from fast_domain.invoke import task
    
    @task(track=True)
    def error_task(ctx):
        raise RuntimeError("test error")

    collection = Collection()
    collection.add_task(error_task, name="error-task")
    collection._fast_domain_config = config

    # Create executor and context
    executor = TrackedExecutor(collection)
    context = Context(config=config)

    # Execute task (should raise)
    with pytest.raises(RuntimeError):
        executor.execute(("error-task", {}))

    # Verify is_running is False
    log = _get_latest_task_log(db_manager)
    assert log["is_running"] is False


def test_executor_without_task_name():
    """タスク名が取得できない場合は通常実行する"""
    db_manager = DatabaseManager()
    _reset_task_logs_table(db_manager)

    # Mock config
    config = Mock()
    config.tasks = Mock()
    config.tasks.enable_message_logging = False
    config.tasks.check_duplicate = False
    config.tasks.block_without_psutil = True

    collection = Collection()
    executor = TrackedExecutor(collection, config=config)

    # Execute with no args (should not crash)
    result = executor.execute()

    # No TaskLog should be created
    assert _get_task_logs_count(db_manager) == 0
