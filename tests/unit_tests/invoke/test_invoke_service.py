import pytest
from unittest.mock import Mock, patch

from fast_domain.invoke.registry import CachedTaskMetadata
from fast_domain.invoke.service import (
    TaskExecutionResult,
    TaskMetadata,
    TaskNotApiEnabledError,
    TaskNotFoundError,
    execute_invoke_task,
    get_api_enabled_tasks,
)


class TestTaskMetadata:
    def test_task_metadata_to_dict(self):
        metadata = TaskMetadata(
            name="backup",
            doc="Backup database",
            track=True,
            api_enabled=True,
        )

        assert metadata.to_dict() == {
            "name": "backup",
            "doc": "Backup database",
            "track": True,
            "api_enabled": True,
            "is_running": False,
        }


class TestGetApiEnabledTasks:
    def test_get_api_enabled_tasks_uses_registry_snapshot(self):
        snapshot = Mock()
        snapshot.api_metadata = [
            CachedTaskMetadata(
                name="backup",
                doc="Backup database.",
                track=True,
                api_enabled=True,
            )
        ]

        with patch(
            "fast_domain.invoke.service.get_task_registry",
            return_value=snapshot,
        ), patch(
            "fast_domain.invoke.service.TaskLogManager.get_running_task_names",
            return_value={"backup"},
        ):
            tasks = get_api_enabled_tasks()

        assert tasks == [
            TaskMetadata(
                name="backup",
                doc="Backup database.",
                track=True,
                api_enabled=True,
                is_running=True,
            )
        ]


class TestTaskExecutionResult:
    def test_task_execution_result_to_dict(self):
        result = TaskExecutionResult(status="success", stdout="ok", task_log_id=42)

        assert result.to_dict() == {
            "status": "success",
            "stdout": "ok",
            "stderr": "",
            "error_type": "",
            "error_message": "",
            "task_log_id": 42,
        }


class TestExecuteInvokeTask:
    def test_execute_api_task_not_found(self):
        with patch("fast_domain.invoke.service.get_task_registry") as mock_registry:
            mock_registry.return_value.tasks_by_name = {}
            with pytest.raises(TaskNotFoundError):
                execute_invoke_task("nonexistent-task")

    def test_execute_api_task_api_not_enabled(self):
        with patch("fast_domain.invoke.service.get_task_by_name") as mock_get:
            mock_task = Mock()
            mock_task.api_enabled = False
            mock_task.should_track = False
            mock_get.return_value = mock_task

            with pytest.raises(TaskNotApiEnabledError):
                execute_invoke_task("disabled-task")

    def test_execute_api_task_success_basic(self):
        with patch("fast_domain.invoke.service.get_task_by_name") as mock_get, patch(
            "fast_domain.invoke.service.Context"
        ) as mock_context:
            mock_task = Mock()
            mock_task.api_enabled = True
            mock_task.should_track = False
            mock_task.body = Mock(return_value=None)
            mock_get.return_value = mock_task
            mock_context.return_value = Mock()

            result = execute_invoke_task("test-task")

        assert isinstance(result, TaskExecutionResult)
        assert result.status == "success"
        assert result.task_log_id is not None
        mock_task.body.assert_called_once()

    def test_execute_api_task_execution_error(self):
        with patch("fast_domain.invoke.service.get_task_by_name") as mock_get, patch(
            "fast_domain.invoke.service.Context"
        ) as mock_context:
            mock_task = Mock()
            mock_task.api_enabled = True
            mock_task.should_track = False
            mock_task.body = Mock(side_effect=RuntimeError("Database error"))
            mock_get.return_value = mock_task
            mock_context.return_value = Mock()

            result = execute_invoke_task("test-task")

        assert result.status == "error"
        assert result.error_type == "RuntimeError"
        assert "Database error" in result.error_message

    def test_execute_api_task_system_exit_is_normalized_to_error(self):
        with patch("fast_domain.invoke.service.get_task_by_name") as mock_get, patch(
            "fast_domain.invoke.service.Context"
        ) as mock_context:
            mock_task = Mock()
            mock_task.api_enabled = True
            mock_task.should_track = False
            mock_task.body = Mock(side_effect=SystemExit(7))
            mock_get.return_value = mock_task
            mock_context.return_value = Mock()

            result = execute_invoke_task("test-task")

        assert result.status == "error"
        assert result.error_type == "SystemExit"
        assert result.error_message == "7"

    def test_execute_api_task_tracking_disabled_globally(self):
        with patch("fast_domain.invoke.service.get_task_by_name") as mock_get, patch(
            "fast_domain.invoke.service.Context"
        ) as mock_context, patch(
            "fast_domain.invoke.service._get_task_tracking_settings",
            return_value={
                "enable_tracking": False,
                "enable_message_logging": True,
                "check_duplicate": True,
                "block_without_psutil": True,
            },
        ):
            mock_task = Mock()
            mock_task.api_enabled = True
            mock_task.should_track = True
            mock_task.body = Mock(return_value=None)
            mock_get.return_value = mock_task
            mock_context.return_value = Mock()

            result = execute_invoke_task("tracked-task")

        assert result.status == "success"
        assert result.task_log_id is None
