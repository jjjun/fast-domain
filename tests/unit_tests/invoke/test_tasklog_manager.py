"""Unit tests for TaskLogManager"""

from typing import Dict
from unittest.mock import MagicMock, patch

import pytest

from fast_domain.invoke.manager import TaskLogManager, TaskAlreadyRunningError
from fast_domain.invoke.models import TaskLog
from repom.database import _db_manager


def _reset_task_logs_table() -> None:
    """Reset TaskLog table for testing"""
    with _db_manager.get_sync_transaction() as session:
        TaskLog.__table__.drop(bind=session.bind, checkfirst=True)
        TaskLog.__table__.create(bind=session.bind, checkfirst=True)


def _get_latest_task_log() -> Dict[str, object]:
    """Get the latest TaskLog as a dict"""
    with _db_manager.get_sync_transaction() as session:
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


def _get_task_logs_count() -> int:
    """Get total count of TaskLog records"""
    with _db_manager.get_sync_transaction() as session:
        return session.query(TaskLog).count()


class TestTaskLogManagerCreate:
    """Test TaskLogManager.create() method"""

    def test_create_basic(self):
        """Create a basic TaskLog"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")

        assert isinstance(task_log_id, int)
        assert task_log_id > 0

        log = _get_latest_task_log()
        assert log["task_name"] == "test_task"
        assert log["is_running"] is True
        assert log["error_type"] == ""

    def test_create_creates_table_if_not_exists(self):
        """Create should create TaskLog table if it doesn't exist"""
        # Drop the table
        with _db_manager.get_sync_transaction() as session:
            TaskLog.__table__.drop(bind=session.bind, checkfirst=True)

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        # This should create the table
        task_log_id = manager.create("test_task")

        assert isinstance(task_log_id, int)
        assert _get_task_logs_count() == 1

    def test_create_duplicate_check_disabled(self):
        """Create should not check for duplicates when check_duplicate=False"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,  # Disabled
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        # Create first task
        manager.create("test_task")
        # Create second task with same name (should not raise)
        manager.create("test_task")

        assert _get_task_logs_count() == 2

    def test_create_duplicate_check_enabled_same_task_completes(self):
        """Create allows same task if is_running=False"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        # Create first task and finalize it
        task_log_id = manager.create("test_task")
        manager.finalize(task_log_id)

        # Create second task with same name (should work because first is finalized)
        task_log_id2 = manager.create("test_task")

        assert task_log_id != task_log_id2
        assert _get_task_logs_count() == 2

        # Verify first one is not running
        with _db_manager.get_sync_transaction() as session:
            log1 = session.query(TaskLog).filter_by(id=task_log_id).first()
            assert log1.is_running is False

    @patch("fast_domain.invoke.manager.psutil")
    def test_create_duplicate_check_enabled_running_with_psutil(self, mock_psutil):
        """Create should raise if task is already running (with psutil)"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,
        }

        # Mock psutil to return a running process
        mock_process = MagicMock()
        mock_process.is_running.return_value = True
        mock_psutil.Process.return_value = mock_process
        mock_psutil.NoSuchProcess = ProcessLookupError

        manager = TaskLogManager(settings)

        # Create first task
        manager.create("test_task")

        # Try to create second task (should raise)
        with pytest.raises(TaskAlreadyRunningError):
            manager.create("test_task")

    @patch("fast_domain.invoke.manager.psutil", None)
    def test_create_duplicate_check_enabled_no_psutil_block_true(self):
        """Create should raise when psutil not available and block_without_psutil=True"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,  # Should block
        }
        manager = TaskLogManager(settings)

        # Create first task
        manager.create("test_task")

        # Try to create second task (should raise because psutil not available)
        with pytest.raises(TaskAlreadyRunningError):
            manager.create("test_task")

    @patch("fast_domain.invoke.manager.psutil", None)
    def test_create_duplicate_check_enabled_no_psutil_block_false(self, caplog):
        """Create should warn but succeed when psutil not available and block_without_psutil=False"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": False,  # Should not block
        }
        manager = TaskLogManager(settings)

        # Create first task
        manager.create("test_task")

        # Create second task (should warn but succeed)
        task_log_id2 = manager.create("test_task")

        assert isinstance(task_log_id2, int)
        assert _get_task_logs_count() == 2


class TestTaskLogManagerUpdateSuccess:
    """Test TaskLogManager.update_success() method"""

    def test_update_success_basic(self):
        """Update TaskLog on success"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")
        manager.update_success(task_log_id, "Task output message")

        log = _get_latest_task_log()
        assert log["message"] == "Task output message"
        assert log["error_type"] == ""

    def test_update_success_empty_message(self):
        """Update should not update if message is empty"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")
        manager.update_success(task_log_id, "")

        log = _get_latest_task_log()
        assert log["message"] == ""

    def test_update_success_message_logging_disabled(self):
        """Update should not update message when enable_message_logging=False"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": False,  # Disabled
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")
        manager.update_success(task_log_id, "Task output message")

        log = _get_latest_task_log()
        assert log["message"] == ""


class TestTaskLogManagerUpdateError:
    """Test TaskLogManager.update_error() method"""

    def test_update_error_basic(self):
        """Update TaskLog on error"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")

        try:
            raise ValueError("Test error message")
        except ValueError as e:
            manager.update_error(task_log_id, e, "Task output with error")

        log = _get_latest_task_log()
        assert log["error_type"] == "ValueError"
        assert log["message"] == "Task output with error"
        assert log["option_json"] is not None
        assert "traceback" in log["option_json"]

    def test_update_error_message_logging_disabled(self):
        """Update should not save message when enable_message_logging=False"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": False,  # Disabled
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")

        try:
            raise ValueError("Test error message")
        except ValueError as e:
            manager.update_error(task_log_id, e, "Task output with error")

        log = _get_latest_task_log()
        assert log["error_type"] == "ValueError"
        assert log["message"] == ""  # Message should be empty
        assert log["option_json"] is not None
        assert "traceback" in log["option_json"]

    def test_update_error_preserves_existing_option_json(self):
        """Update error should preserve existing option_json"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")

        # Update with initial error
        try:
            raise ValueError("Test error")
        except ValueError as e:
            manager.update_error(task_log_id, e, "Output")

        # Verify traceback was saved
        log = _get_latest_task_log()
        assert "traceback" in log["option_json"]
        traceback_content = log["option_json"]["traceback"]

        # Verify traceback contains the error
        assert "ValueError: Test error" in traceback_content


class TestTaskLogManagerFinalize:
    """Test TaskLogManager.finalize() method"""

    def test_finalize_basic(self):
        """Finalize should set is_running=False"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")
        assert _get_latest_task_log()["is_running"] is True

        manager.finalize(task_log_id)
        assert _get_latest_task_log()["is_running"] is False

    def test_finalize_nonexistent_log(self):
        """Finalize should handle nonexistent log gracefully"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        # Should not raise
        manager.finalize(999)


class TestTaskLogManagerGetRunningTaskNames:
    """Test TaskLogManager.get_running_task_names() method"""

    def test_get_running_task_names_returns_only_running_tasks(self):
        """Only TaskLog rows with is_running=True should be returned."""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        running_task_id = manager.create("running_task")
        finished_task_id = manager.create("finished_task")
        manager.finalize(finished_task_id)

        running_names = TaskLogManager.get_running_task_names()

        assert "running_task" in running_names
        assert "finished_task" not in running_names

        manager.finalize(running_task_id)

    def test_get_running_task_names_returns_empty_when_all_tasks_finished(self):
        """No task names should be returned when all logs are finalized."""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("finished_task")
        manager.finalize(task_log_id)

        running_names = TaskLogManager.get_running_task_names()

        assert running_names == set()

    @patch("fast_domain.invoke.manager.psutil")
    def test_get_running_task_names_clears_stale_records_via_psutil(self, mock_psutil):
        """Stale is_running=True records whose process is no longer alive are cleaned up."""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        # Create a task log but do NOT finalize it (simulates a crashed process)
        manager.create("stale_task")

        # Mock psutil: the PID no longer exists
        mock_psutil.Process.side_effect = ProcessLookupError
        mock_psutil.NoSuchProcess = ProcessLookupError

        running_names = TaskLogManager.get_running_task_names()

        # Stale task should NOT appear as running
        assert "stale_task" not in running_names

        # DB record should be cleaned up (is_running=False)
        with _db_manager.get_sync_transaction() as session:
            from fast_domain.invoke.models import TaskLog as TL
            log = session.query(TL).filter_by(task_name="stale_task").first()
            assert log.is_running is False

    @patch("fast_domain.invoke.manager.psutil")
    def test_get_running_task_names_keeps_alive_processes(self, mock_psutil):
        """Tasks whose process is confirmed alive are returned as running."""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        manager.create("alive_task")

        # Mock psutil: process is alive
        mock_process = MagicMock()
        mock_process.is_running.return_value = True
        mock_psutil.Process.return_value = mock_process
        mock_psutil.NoSuchProcess = ProcessLookupError

        running_names = TaskLogManager.get_running_task_names()

        assert "alive_task" in running_names

    @patch("fast_domain.invoke.manager.psutil")
    def test_get_running_task_names_checks_latest_per_task_only(self, mock_psutil):
        """When a task has multiple running logs, only the latest one is checked."""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        # Same task name twice -> two running rows in DB
        manager.create("same_task")
        manager.create("same_task")

        mock_process = MagicMock()
        mock_process.is_running.return_value = True
        mock_psutil.Process.return_value = mock_process
        mock_psutil.NoSuchProcess = ProcessLookupError

        running_names = TaskLogManager.get_running_task_names()

        assert "same_task" in running_names
        assert mock_psutil.Process.call_count == 1


class TestTaskLogManagerIntegration:
    """Integration tests for TaskLogManager"""

    def test_complete_workflow_success(self):
        """Complete workflow: create -> update_success -> finalize"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        # Create
        task_log_id = manager.create("test_task")
        assert isinstance(task_log_id, int)

        # Update success
        manager.update_success(task_log_id, "Output from task")
        log = _get_latest_task_log()
        assert log["message"] == "Output from task"
        assert log["error_type"] == ""

        # Finalize
        manager.finalize(task_log_id)
        log = _get_latest_task_log()
        assert log["is_running"] is False

    def test_complete_workflow_error(self):
        """Complete workflow: create -> update_error -> finalize"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        # Create
        task_log_id = manager.create("error_task")

        # Update error
        try:
            raise RuntimeError("Task failed!")
        except RuntimeError as e:
            manager.update_error(task_log_id, e, "Task output with error")

        log = _get_latest_task_log()
        assert log["error_type"] == "RuntimeError"
        assert "Task output with error" in log["message"]

        # Finalize
        manager.finalize(task_log_id)
        log = _get_latest_task_log()
        assert log["is_running"] is False

    def test_multiple_tasks_concurrent(self):
        """Test multiple tasks can be tracked concurrently"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,  # Allow duplicates
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        # Create multiple tasks
        task_log_id1 = manager.create("task1")
        task_log_id2 = manager.create("task2")
        task_log_id3 = manager.create("task1")  # Another task1

        assert task_log_id1 != task_log_id2
        assert task_log_id2 != task_log_id3

        # Update them independently
        manager.update_success(task_log_id1, "Output 1")
        manager.update_success(task_log_id2, "Output 2")

        try:
            raise ValueError("Error in task 3")
        except ValueError as e:
            manager.update_error(task_log_id3, e, "Output 3 with error")

        # Finalize all
        manager.finalize(task_log_id1)
        manager.finalize(task_log_id2)
        manager.finalize(task_log_id3)

        # Verify all are finalized
        assert _get_task_logs_count() == 3
        with _db_manager.get_sync_transaction() as session:
            all_logs = session.query(TaskLog).all()
            for log in all_logs:
                assert log.is_running is False
