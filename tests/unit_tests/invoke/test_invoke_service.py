import pytest
from unittest.mock import Mock, patch

from fast_domain.invoke.registry import CachedTaskMetadata, TaskRegistryNotReadyError
from fast_domain.invoke.service import (
    CronTaskMetadata,
    TaskExecutionResult,
    TaskMetadata,
    TaskNotApiEnabledError,
    TaskNotFoundError,
    execute_invoke_task,
    get_cron_configured_tasks,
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


class TestCronTaskMetadata:
    def test_cron_task_metadata_to_dict(self):
        metadata = CronTaskMetadata(
            name="assets.purge",
            doc="Purge assets",
            track=True,
            api_enabled=True,
            arq_cron={"hour": 12, "minute": 4},
        )

        assert metadata.to_dict() == {
            "name": "assets.purge",
            "doc": "Purge assets",
            "track": True,
            "api_enabled": True,
            "is_running": False,
            "arq_cron": {"hour": 12, "minute": 4},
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

    def test_get_api_enabled_tasks_can_skip_running_lookup(self):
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
        ) as mock_running:
            tasks = get_api_enabled_tasks(include_running=False)

        mock_running.assert_not_called()
        assert tasks == [
            TaskMetadata(
                name="backup",
                doc="Backup database.",
                track=True,
                api_enabled=True,
                is_running=False,
            )
        ]


class TestGetCronConfiguredTasks:
    def test_get_cron_configured_tasks_filters_tasks_with_arq_cron(self):
        snapshot = Mock()
        snapshot.cron_metadata = [
            CronTaskMetadata(
                name="ops.nightly-cleanup",
                doc="Nightly cleanup.",
                track=True,
                api_enabled=False,
                arq_cron={"hour": 3, "minute": 15},
            )
        ]

        with patch(
            "fast_domain.invoke.service.get_task_registry",
            return_value=snapshot,
        ):
            tasks = get_cron_configured_tasks()

        assert tasks == [
            CronTaskMetadata(
                name="ops.nightly-cleanup",
                doc="Nightly cleanup.",
                track=True,
                api_enabled=False,
                arq_cron={"hour": 3, "minute": 15},
            )
        ]

    def test_get_cron_configured_tasks_returns_empty_when_no_cron_tasks(self):
        snapshot = Mock()
        snapshot.cron_metadata = []

        with patch(
            "fast_domain.invoke.service.get_task_registry",
            return_value=snapshot,
        ):
            tasks = get_cron_configured_tasks()

        assert tasks == []

    def test_get_cron_configured_tasks_builds_registry_when_not_ready(self):
        snapshot = Mock()
        snapshot.cron_metadata = [
            CronTaskMetadata(
                name="tasks.cleanup-task-logs",
                doc="Cleanup task logs.",
                track=True,
                api_enabled=True,
                arq_cron={"hour": 12, "minute": 6},
            )
        ]

        with patch(
            "fast_domain.invoke.service.get_task_registry",
            side_effect=TaskRegistryNotReadyError("Task registry has not been built yet"),
        ), patch(
            "fast_domain.invoke.service.build_task_registry",
            return_value=snapshot,
        ) as mock_build:
            tasks = get_cron_configured_tasks()

        mock_build.assert_called_once_with()
        assert tasks == [
            CronTaskMetadata(
                name="tasks.cleanup-task-logs",
                doc="Cleanup task logs.",
                track=True,
                api_enabled=True,
                arq_cron={"hour": 12, "minute": 6},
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
            "fast_domain.invoke.service.get_task_tracking_settings",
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
