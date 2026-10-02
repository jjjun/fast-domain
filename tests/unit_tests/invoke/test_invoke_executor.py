"""Unit tests for Invoke TrackedExecutor."""

import logging
import os
import sys
import threading
from types import ModuleType
from typing import Dict
from unittest.mock import Mock

import pytest
from invoke import Collection, Context
from repom.database import get_reusable_sync_transaction

from fast_domain.errorlog.capture import ErrorLogCapture
from fast_domain.errorlog.config import ErrorLogConfig
from fast_domain.errorlog.models import ErrorLog
from fast_domain.invoke.executor import TrackedExecutor
from fast_domain.invoke.manager import (
    TaskAlreadyRunningError,
)
from fast_domain.invoke.models import TaskLog, TaskStatus
from tests.support.invoke import (
    get_latest_task_log,
    get_task_logs_count,
    make_executor_config,
)

pytestmark = pytest.mark.usefixtures("clean_task_logs", "clean_error_logs")


def _get_task_logs() -> list[Dict[str, object]]:
    with get_reusable_sync_transaction() as session:
        logs = session.query(TaskLog).order_by(TaskLog.id.asc()).all()
        return [
            {
                "task_name": log.task_name,
                "error_type": log.error_type,
                "message": log.message,
                "status": log.status,
                "pid": log.pid,
                "option_json": log.option_json,
            }
            for log in logs
        ]


def test_executor_creates_task_log():
    """Executor creates a TaskLog when a tracked task runs."""
    from fast_domain.invoke import task

    config = make_executor_config()

    @task(track=True)
    def sample_task(ctx):
        return "done"

    collection = Collection()
    collection.add_task(sample_task, name="sample-task")
    collection._fast_domain_config = config

    executor = TrackedExecutor(collection)
    Context(config=config)

    executor.execute(("sample-task", {}))

    log = get_latest_task_log()
    assert log["task_name"] == "sample-task"
    assert log["error_type"] == ""
    assert log["status"] == TaskStatus.success.value
    assert log["pid"] == os.getpid()


def test_executor_does_not_create_task_log_when_tracking_is_disabled():
    """Executor runs tracked tasks without TaskLog when tracking is disabled."""
    from fast_domain.invoke import task

    config = make_executor_config(enable_tracking=False)

    executions = []

    @task(track=True)
    def sample_task(ctx):
        executions.append("done")

    collection = Collection()
    collection.add_task(sample_task, name="sample-task")
    collection._fast_domain_config = config

    TrackedExecutor(collection).execute(("sample-task", {}))

    assert executions == ["done"]
    assert get_task_logs_count() == 0


def test_cli_collection_uses_runtime_config_when_tracking_is_disabled(monkeypatch):
    """Invoke's cloned Collection retains runtime tracking settings."""
    from fast_domain.config import config as runtime_config
    from fast_domain.invoke import task
    monkeypatch.setattr(runtime_config.tasks, "enable_tracking", False)
    monkeypatch.setattr(runtime_config.tasks, "enable_message_logging", True)
    monkeypatch.setattr(runtime_config.tasks, "max_stored_message_chars", 128)
    monkeypatch.setattr(runtime_config.tasks, "check_duplicate", False)
    monkeypatch.setattr(runtime_config.tasks, "block_without_psutil", False)
    monkeypatch.setattr(runtime_config.errorlog, "enable", False)

    executions = []

    @task(track=True)
    def sample_task(ctx):
        executions.append("done")

    collection = Collection()
    collection.add_task(sample_task, name="sample-task")
    collection._fast_domain_config = runtime_config

    module = ModuleType("tasks")
    module.ns = collection
    cli_collection = Collection.from_module(module)
    assert not hasattr(cli_collection, "_fast_domain_config")

    executor = TrackedExecutor(cli_collection)

    assert executor.task_log_manager.enable_tracking is False
    assert executor.task_log_manager.enable_message_logging is True
    assert executor.task_log_manager.max_stored_message_chars == 128
    assert executor.task_log_manager.check_duplicate is False
    assert executor.task_log_manager.block_without_psutil is False

    executor.execute(("sample-task", {}))

    assert executions == ["done"]
    assert get_task_logs_count() == 0


def test_cli_collection_uses_runtime_duplicate_setting(monkeypatch):
    """Invoke's cloned Collection honors disabled duplicate checks."""
    from fast_domain.config import config as runtime_config
    from fast_domain.invoke import task
    monkeypatch.setattr(runtime_config.tasks, "enable_tracking", True)
    monkeypatch.setattr(runtime_config.tasks, "check_duplicate", False)
    monkeypatch.setattr(runtime_config.errorlog, "enable", False)

    with get_reusable_sync_transaction() as session:
        session.add(
            TaskLog(
                task_name="duplicate-task",
                status=TaskStatus.running.value,
                error_type="",
                message="",
                pid=os.getpid(),
            )
        )

    executions = []

    @task(track=True)
    def duplicate_task(ctx):
        executions.append("done")

    collection = Collection()
    collection.add_task(duplicate_task, name="duplicate-task")
    collection._fast_domain_config = runtime_config

    module = ModuleType("tasks")
    module.ns = collection
    cli_collection = Collection.from_module(module)
    TrackedExecutor(cli_collection).execute(("duplicate-task", {}))

    assert executions == ["done"]
    assert get_task_logs_count() == 2


def test_executor_tracks_resource_tasks_when_tracking_is_disabled():
    """Resource locks retain TaskLog tracking when ordinary tracking is disabled."""
    from fast_domain.invoke import task

    config = make_executor_config(enable_tracking=False)

    @task(resource="shared-resource")
    def sample_task(ctx):
        return "done"

    collection = Collection()
    collection.add_task(sample_task, name="sample-task")
    collection._fast_domain_config = config

    TrackedExecutor(collection).execute(("sample-task", {}))

    log = get_latest_task_log()
    assert log["task_name"] == "sample-task"
    assert log["status"] == TaskStatus.success.value


def test_executor_persists_structured_result():
    """Executor stores a tracked task's mapping return value."""
    from fast_domain.invoke import task

    config = make_executor_config()

    @task(track=True)
    def summary_task(ctx):
        return {"processed": 3, "errors": 0}

    collection = Collection()
    collection.add_task(summary_task, name="summary-task")
    collection._fast_domain_config = config

    executor = TrackedExecutor(collection)

    executor.execute(("summary-task", {}))

    log = get_latest_task_log()
    assert log["task_name"] == "summary-task"
    assert log["message"] == ""
    assert log["option_json"]["result"] == {"processed": 3, "errors": 0}


def test_executor_runs_async_task_body():
    """Executor runs an async task body and records its result."""
    from fast_domain.invoke import task

    config = make_executor_config()

    @task(track=True)
    async def summary_task(ctx):
        return {"processed": 3, "errors": 0}

    collection = Collection()
    collection.add_task(summary_task, name="summary-task")
    collection._fast_domain_config = config

    executor = TrackedExecutor(collection)

    executor.execute(("summary-task", {}))

    log = get_latest_task_log()
    assert log["task_name"] == "summary-task"
    assert log["status"] == TaskStatus.success.value
    assert log["option_json"]["result"] == {"processed": 3, "errors": 0}


def test_executor_captures_output():
    """Executor captures stdout and stderr."""
    from fast_domain.invoke import task

    config = make_executor_config(enable_message_logging=True)

    @task(track=True)
    def print_task(ctx):
        print("stdout line")
        sys.stderr.write("stderr line\n")
        return "done"

    collection = Collection()
    collection.add_task(print_task, name="print-task")
    collection._fast_domain_config = config

    executor = TrackedExecutor(collection)
    Context(config=config)

    executor.execute(("print-task", {}))

    log = get_latest_task_log()
    assert "stdout line" in log["message"]
    assert "stderr line" in log["message"]


def test_executor_records_bounded_stream_truncation():
    from fast_domain.invoke import task

    config = make_executor_config(enable_message_logging=True, max_stored_message_chars=64)

    @task(track=True)
    def noisy_task(ctx):
        print("stdout-" + ("o" * 100) + "-tail")
        sys.stderr.write("short stderr\n")

    collection = Collection()
    collection.add_task(noisy_task, name="noisy-task")
    collection._fast_domain_config = config

    TrackedExecutor(collection).execute(("noisy-task", {}))

    log = get_latest_task_log()
    assert log["option_json"]["output_truncation"] == {
        "max_chars_per_stream": 64,
        "stdout": True,
        "stderr": False,
    }


def test_executor_records_error():
    """Executor records task errors."""
    from fast_domain.invoke import task

    config = make_executor_config(enable_message_logging=True)

    @task(track=True)
    def failing_task(ctx):
        print("before failure")
        raise ValueError("boom")

    collection = Collection()
    collection.add_task(failing_task, name="failing-task")
    collection._fast_domain_config = config

    executor = TrackedExecutor(collection)
    Context(config=config)

    with pytest.raises(ValueError):
        executor.execute(("failing-task", {}))

    log = get_latest_task_log()
    assert log["task_name"] == "failing-task"
    assert log["error_type"] == "ValueError"
    assert "before failure" in log["message"]
    assert "ValueError: boom" in log["option_json"]["traceback"]
    assert log["status"] == TaskStatus.error.value


def test_executor_tracks_multi_task_failure_per_task():
    """A later task failure must not mark earlier task logs as error."""
    from fast_domain.invoke import task

    config = make_executor_config(enable_message_logging=True)

    @task(track=True)
    def first_task(ctx):
        print("first output")
        return "first-done"

    @task(track=True)
    def second_task(ctx):
        print("second output")
        raise RuntimeError("second failed")

    collection = Collection()
    collection.add_task(first_task, name="first-task")
    collection.add_task(second_task, name="second-task")
    collection._fast_domain_config = config

    executor = TrackedExecutor(collection)

    with pytest.raises(RuntimeError, match="second failed"):
        executor.execute(("first-task", {}), ("second-task", {}))

    logs = _get_task_logs()
    assert len(logs) == 2

    first_log, second_log = logs
    assert first_log["task_name"] == "first-task"
    assert first_log["status"] == TaskStatus.success.value
    assert first_log["error_type"] == ""
    assert "first output" in first_log["message"]
    assert "second output" not in first_log["message"]

    assert second_log["task_name"] == "second-task"
    assert second_log["status"] == TaskStatus.error.value
    assert second_log["error_type"] == "RuntimeError"
    assert "second output" in second_log["message"]
    assert "first output" not in second_log["message"]


def test_executor_blocks_duplicate_with_psutil():
    """Executor blocks duplicate execution when psutil confirms the process."""

    with get_reusable_sync_transaction() as session:
        session.add(
            TaskLog(
                task_name="duplicate-task",
                status=TaskStatus.running.value,
                error_type="",
                message="",
                pid=os.getpid(),
            )
        )

    config = make_executor_config(check_duplicate=True)

    from fast_domain.invoke import task

    @task(track=True)
    def duplicate_task(ctx):
        return "done"

    collection = Collection()
    collection.add_task(duplicate_task, name="duplicate-task")
    collection._fast_domain_config = config

    executor = TrackedExecutor(collection)
    Context(config=config)

    with pytest.raises(TaskAlreadyRunningError):
        executor.execute(("duplicate-task", {}))

    assert get_task_logs_count() == 1


def test_executor_blocks_without_psutil(monkeypatch: pytest.MonkeyPatch):
    """Executor blocks active rows when psutil is unavailable."""

    with get_reusable_sync_transaction() as session:
        session.add(
            TaskLog(
                task_name="blocked-task",
                status=TaskStatus.running.value,
                error_type="",
                message="",
                pid=99999,
            )
        )

    monkeypatch.setattr("fast_domain.invoke.manager.psutil", None)

    config = make_executor_config(check_duplicate=True)

    from fast_domain.invoke import task

    @task(track=True)
    def blocked_task(ctx):
        return "done"

    collection = Collection()
    collection.add_task(blocked_task, name="blocked-task")
    collection._fast_domain_config = config

    executor = TrackedExecutor(collection)
    Context(config=config)

    with pytest.raises(TaskAlreadyRunningError):
        executor.execute(("blocked-task", {}))

    assert get_task_logs_count() == 1


def test_executor_allows_without_psutil_when_configured(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    """block_without_psutil=False allows execution with a warning."""

    with get_reusable_sync_transaction() as session:
        session.add(
            TaskLog(
                task_name="opt-out-task",
                status=TaskStatus.running.value,
                error_type="",
                message="",
                pid=88888,
            )
        )

    monkeypatch.setattr("fast_domain.invoke.manager.psutil", None)

    config = make_executor_config(check_duplicate=True, block_without_psutil=False)

    from fast_domain.invoke import task

    @task(track=True)
    def opt_out_task(ctx):
        return "done"

    collection = Collection()
    collection.add_task(opt_out_task, name="opt-out-task")
    collection._fast_domain_config = config

    executor = TrackedExecutor(collection)
    Context(config=config)

    with caplog.at_level("WARNING"):
        executor.execute(("opt-out-task", {}))

    log = get_latest_task_log()
    assert log["task_name"] == "opt-out-task"
    assert log["status"] == TaskStatus.success.value
    assert log["pid"] == os.getpid()
    assert get_task_logs_count() == 2
    assert any("psutil not installed" in record.message for record in caplog.records)


def test_executor_without_collection_config_uses_runtime_config(monkeypatch):
    """Executor falls back to the loaded runtime config when none is attached."""

    from fast_domain.config import config as runtime_config

    monkeypatch.setattr(runtime_config.tasks, "enable_tracking", True)
    monkeypatch.setattr(runtime_config.tasks, "enable_message_logging", False)
    monkeypatch.setattr(runtime_config.tasks, "max_stored_message_chars", 128)
    monkeypatch.setattr(runtime_config.tasks, "check_duplicate", False)
    monkeypatch.setattr(runtime_config.tasks, "block_without_psutil", False)
    monkeypatch.setattr(runtime_config.errorlog, "enable", False)

    from fast_domain.invoke import task

    @task(track=True)
    def no_config_task(ctx):
        return "done"

    collection = Collection()
    collection.add_task(no_config_task, name="no-config-task")

    executor = TrackedExecutor(collection, config=None)

    assert executor.task_log_manager.enable_tracking is True
    assert executor.task_log_manager.enable_message_logging is False
    assert executor.task_log_manager.max_stored_message_chars == 128
    assert executor.task_log_manager.check_duplicate is False
    assert executor.task_log_manager.block_without_psutil is False

    Context()
    executor.execute(("no-config-task", {}))

    log = get_latest_task_log()
    assert log["task_name"] == "no-config-task"
    assert log["status"] == TaskStatus.success.value


def test_executor_without_task_name():
    """Executor does nothing when no task is requested."""

    config = make_executor_config()

    collection = Collection()
    executor = TrackedExecutor(collection, config=config)

    executor.execute()

    assert get_task_logs_count() == 0


def test_executor_installs_and_stops_errorlog_capture(monkeypatch):
    from fast_domain.invoke import task

    logging_capture = Mock()
    monkeypatch.setattr(
        "fast_domain.errorlog.capture.install_errorlog_logging",
        Mock(return_value=logging_capture),
    )

    config = make_executor_config(errorlog_enable=True)

    @task(track=True)
    def sample_task(ctx):
        return "done"

    collection = Collection()
    collection.add_task(sample_task, name="sample-task")
    collection._fast_domain_config = config

    TrackedExecutor(collection).execute(("sample-task", {}))

    logging_capture.stop.assert_called_once()


def test_executor_stops_errorlog_capture_after_task_failure(monkeypatch):
    from fast_domain.invoke import task

    logging_capture = Mock()
    monkeypatch.setattr(
        "fast_domain.errorlog.capture.install_errorlog_logging",
        Mock(return_value=logging_capture),
    )

    config = make_executor_config(errorlog_enable=True)

    @task(track=True)
    def failing_task(ctx):
        raise RuntimeError("boom")

    collection = Collection()
    collection.add_task(failing_task, name="failing-task")
    collection._fast_domain_config = config

    with pytest.raises(RuntimeError, match="boom"):
        TrackedExecutor(collection).execute(("failing-task", {}))

    logging_capture.stop.assert_called_once()


def _signal_errorlog_persisted(monkeypatch):
    capture_drained = threading.Event()
    persist = ErrorLogCapture._persist

    def persist_and_signal(capture, batch):
        persist(capture, batch)
        capture_drained.set()

    monkeypatch.setattr(ErrorLogCapture, "_persist", persist_and_signal)
    return capture_drained


def test_executor_persists_tracked_task_failure_to_error_logs(
    file_backed_task_log_database, monkeypatch
):
    from fast_domain.invoke import task

    capture_drained = _signal_errorlog_persisted(monkeypatch)
    config = make_executor_config(errorlog=ErrorLogConfig(enable=True))

    @task(track=True)
    def failing_task(ctx):
        raise RuntimeError("error log failure")

    collection = Collection()
    collection.add_task(failing_task, name="failing-task")
    collection._fast_domain_config = config

    with pytest.raises(RuntimeError, match="error log failure"):
        TrackedExecutor(collection).execute(("failing-task", {}))

    assert capture_drained.wait(timeout=5)

    with get_reusable_sync_transaction() as session:
        records = [
            record.source
            for record in session.query(ErrorLog).filter_by(
                logger_name="fast_domain.invoke.tracking"
            )
        ]

    assert len(records) == 1
    assert records[0] == "internal"


def test_executor_persists_errorlog_when_tracking_is_disabled(
    file_backed_task_log_database, monkeypatch
):
    from fast_domain.invoke import task
    capture_drained = _signal_errorlog_persisted(monkeypatch)
    config = make_executor_config(
        enable_tracking=False, errorlog=ErrorLogConfig(enable=True)
    )

    @task(track=True)
    def failing_task(ctx):
        raise RuntimeError("error log failure with tracking disabled")

    collection = Collection()
    collection.add_task(failing_task, name="failing-task")
    collection._fast_domain_config = config

    with pytest.raises(RuntimeError, match="error log failure with tracking disabled"):
        TrackedExecutor(collection).execute(("failing-task", {}))

    assert capture_drained.wait(timeout=5)

    with get_reusable_sync_transaction() as session:
        records = session.query(ErrorLog).filter_by(
            logger_name="fast_domain.invoke.tracking"
        ).all()

    assert len(records) == 1
    assert get_task_logs_count() == 0


def test_executor_and_app_share_live_errorlog_capture(
    file_backed_task_log_database, monkeypatch
):
    from fast_domain import create_app
    from fast_domain.config import config as app_config
    from fast_domain.invoke import task
    capture_drained = _signal_errorlog_persisted(monkeypatch)
    monkeypatch.setattr(app_config.errorlog, "enable", True)
    config = make_executor_config(errorlog=app_config.errorlog)

    @task
    def server(ctx):
        app = create_app()
        app.state.errorlog_logging.stop()
        logging.getLogger("fast_domain.server_shape").error("server shape error")

    collection = Collection()
    collection.add_task(server, name="server")
    collection._fast_domain_config = config

    TrackedExecutor(collection).execute(("server", {}))
    assert capture_drained.wait(timeout=5)

    with get_reusable_sync_transaction() as session:
        records = session.query(ErrorLog).filter_by(
            logger_name="fast_domain.server_shape"
        ).all()

    assert len(records) == 1
