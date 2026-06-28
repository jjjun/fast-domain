from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from fast_domain.invoke.metadata import TaskMetadata, TaskParameterMetadata
from fast_domain.invoke.registry import TaskRegistryNotReadyError
from fast_domain.invoke.service import (
    CronTaskMetadata,
    TaskExecutionResult,
    TaskNotApiEnabledError,
    TaskNotFoundError,
    enqueue_invoke_task,
    enqueue_invoke_task_allowing_duplicate_task_log,
    execute_invoke_task,
    get_api_enabled_task_payloads,
    get_api_enabled_tasks,
    get_cron_configured_tasks,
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
            "parameters": [],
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
            "parameters": [],
            "arq_cron": {"hour": 12, "minute": 4},
        }


class TestGetApiEnabledTasks:
    def test_get_api_enabled_tasks_uses_registry_snapshot(self):
        snapshot = Mock()
        snapshot.api_metadata = [
            TaskMetadata(
                name="backup",
                doc="Backup database.",
                track=True,
                api_enabled=True,
                parameters=[
                    TaskParameterMetadata(
                        api_name="destination",
                        cli_names=["destination", "d"],
                        kind="str",
                        required=False,
                        default="/tmp/backup",
                    )
                ],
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
                parameters=[
                    TaskParameterMetadata(
                        api_name="destination",
                        cli_names=["destination", "d"],
                        kind="str",
                        required=False,
                        default="/tmp/backup",
                    )
                ],
            )
        ]

    def test_get_api_enabled_tasks_can_skip_running_lookup(self):
        snapshot = Mock()
        snapshot.api_metadata = [
            TaskMetadata(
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


class TestGetApiEnabledTaskPayloads:
    def test_get_api_enabled_task_payloads_can_skip_running_lookup(self):
        snapshot = Mock()
        snapshot.api_metadata_payload = [
            TaskMetadata(
                name="backup",
                doc="Backup database.",
                track=True,
                api_enabled=True,
            ).to_dict()
        ]

        with patch(
            "fast_domain.invoke.service.get_task_registry",
            return_value=snapshot,
        ), patch(
            "fast_domain.invoke.service.TaskLogManager.get_running_task_names",
        ) as mock_running:
            payloads = get_api_enabled_task_payloads(include_running=False)

        mock_running.assert_not_called()
        assert payloads == [
            {
                "name": "backup",
                "doc": "Backup database.",
                "track": True,
                "api_enabled": True,
                "is_running": False,
                "parameters": [],
            }
        ]

    def test_get_api_enabled_task_payloads_overlays_running_state(self):
        snapshot = Mock()
        snapshot.api_metadata_payload = [
            TaskMetadata(name="backup", api_enabled=True).to_dict(),
            TaskMetadata(name="cleanup", api_enabled=True).to_dict(),
        ]

        with patch(
            "fast_domain.invoke.service.get_task_registry",
            return_value=snapshot,
        ), patch(
            "fast_domain.invoke.service.TaskLogManager.get_running_task_names",
            return_value={"cleanup"},
        ) as mock_running:
            payloads = get_api_enabled_task_payloads()

        mock_running.assert_called_once_with()
        assert [payload["is_running"] for payload in payloads] == [False, True]

    def test_get_api_enabled_task_payloads_returns_mutable_copies(self):
        snapshot = Mock()
        snapshot.api_metadata_payload = [
            TaskMetadata(
                name="backup",
                api_enabled=True,
                arq_cron={"hour": 3},
                parameters=[
                    TaskParameterMetadata(
                        api_name="destination",
                        cli_names=["destination", "d"],
                        default="/backups",
                    )
                ],
            ).to_dict()
        ]

        with patch(
            "fast_domain.invoke.service.get_task_registry",
            return_value=snapshot,
        ):
            payloads = get_api_enabled_task_payloads(include_running=False)

        payloads[0]["name"] = "mutated"
        payloads[0]["parameters"][0]["api_name"] = "mutated"
        payloads[0]["arq_cron"]["hour"] = 4

        assert snapshot.api_metadata_payload[0]["name"] == "backup"
        assert snapshot.api_metadata_payload[0]["parameters"][0]["api_name"] == (
            "destination"
        )
        assert snapshot.api_metadata_payload[0]["arq_cron"] == {"hour": 3}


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


class TestEnqueueInvokeTask:
    @pytest.mark.asyncio
    async def test_duplicate_allowed_helper_disables_duplicate_check_for_task_log(
        self,
        monkeypatch,
    ):
        created_settings = {}
        captured_job = {}
        captured_arq_job = {}

        class FakeTaskLogManager:
            def __init__(self, settings):
                created_settings.update(settings)

            def create(self, task_name, *, status):
                assert task_name == "assets.youtube.download"
                assert status == "queued"
                return 123

            def set_arq_job_id(self, task_log_id, arq_job_id):
                captured_arq_job.update(
                    {"task_log_id": task_log_id, "arq_job_id": arq_job_id}
                )

        class FakeRedis:
            async def enqueue_job(self, job_name, *, task_log_id, kwargs):
                captured_job.update(
                    {
                        "job_name": job_name,
                        "task_log_id": task_log_id,
                        "kwargs": kwargs,
                    }
                )
                return SimpleNamespace(job_id="job-123")

        async def fake_get_redis_pool():
            return FakeRedis()

        task = Mock(api_enabled=True, item_scoped=True)
        monkeypatch.setattr("fast_domain.invoke.service.get_task_by_name", lambda _name: task)
        monkeypatch.setattr(
            "fast_domain.invoke.service.get_task_tracking_settings",
            lambda: {
                "enable_tracking": True,
                "enable_message_logging": True,
                "check_duplicate": True,
                "block_without_psutil": True,
            },
        )
        monkeypatch.setattr("fast_domain.invoke.service.TaskLogManager", FakeTaskLogManager)
        monkeypatch.setattr("fast_domain.arq.dependencies.get_redis_pool", fake_get_redis_pool)
        monkeypatch.setattr(
            "fast_domain.arq.invoke_bridge.get_invoke_job_name",
            lambda task_name: f"invoke:{task_name}",
        )

        result = await enqueue_invoke_task_allowing_duplicate_task_log(
            "assets.youtube.download",
            asset_ids="1",
            force=True,
        )

        assert created_settings["check_duplicate"] is False
        assert captured_job == {
            "job_name": "invoke:assets.youtube.download",
            "task_log_id": 123,
            "kwargs": {"asset_ids": "1", "force": True},
        }
        assert captured_arq_job == {
            "task_log_id": 123,
            "arq_job_id": "job-123",
        }
        assert result == {
            "task_log_id": 123,
            "arq_job_id": "job-123",
            "status": "queued",
        }

    @pytest.mark.asyncio
    async def test_enqueue_invoke_task_preserves_allow_duplicate_task_parameter(
        self,
        monkeypatch,
    ):
        captured_job = {}
        captured_arq_job = {}

        class FakeTaskLogManager:
            def __init__(self, settings):
                self.settings = settings

            def create(self, task_name, *, status):
                return 456

            def set_arq_job_id(self, task_log_id, arq_job_id):
                captured_arq_job.update(
                    {"task_log_id": task_log_id, "arq_job_id": arq_job_id}
                )

        class FakeRedis:
            async def enqueue_job(self, job_name, *, task_log_id, kwargs):
                captured_job.update({"task_log_id": task_log_id, "kwargs": kwargs})
                return SimpleNamespace(job_id="job-456")

        async def fake_get_redis_pool():
            return FakeRedis()

        monkeypatch.setattr(
            "fast_domain.invoke.service.get_task_by_name",
            lambda _name: Mock(api_enabled=True),
        )
        monkeypatch.setattr(
            "fast_domain.invoke.service.get_task_tracking_settings",
            lambda: {
                "enable_tracking": True,
                "enable_message_logging": True,
                "check_duplicate": True,
                "block_without_psutil": True,
            },
        )
        monkeypatch.setattr("fast_domain.invoke.service.TaskLogManager", FakeTaskLogManager)
        monkeypatch.setattr("fast_domain.arq.dependencies.get_redis_pool", fake_get_redis_pool)
        monkeypatch.setattr(
            "fast_domain.arq.invoke_bridge.get_invoke_job_name",
            lambda task_name: f"invoke:{task_name}",
        )

        await enqueue_invoke_task(
            "sample.task",
            allow_duplicate=True,
        )

        assert captured_job == {
            "task_log_id": 456,
            "kwargs": {"allow_duplicate": True},
        }
        assert captured_arq_job == {
            "task_log_id": 456,
            "arq_job_id": "job-456",
        }

    @pytest.mark.asyncio
    async def test_enqueue_invoke_task_marks_task_log_error_when_enqueue_fails(
        self,
        monkeypatch,
    ):
        calls = []

        class FakeTaskLogManager:
            def __init__(self, settings):
                self.settings = settings

            def create(self, task_name, *, status):
                calls.append(("create", task_name, status))
                return 789

            def update_error(self, task_log_id, exception, message):
                calls.append(
                    ("update_error", task_log_id, type(exception).__name__, message)
                )

            def finalize(self, task_log_id):
                calls.append(("finalize", task_log_id))

            def set_arq_job_id(self, task_log_id, arq_job_id):
                calls.append(("set_arq_job_id", task_log_id, arq_job_id))

        class FakeRedis:
            async def enqueue_job(self, job_name, *, task_log_id, kwargs):
                raise ConnectionError("redis unavailable")

        async def fake_get_redis_pool():
            return FakeRedis()

        monkeypatch.setattr(
            "fast_domain.invoke.service.get_task_by_name",
            lambda _name: Mock(api_enabled=True),
        )
        monkeypatch.setattr(
            "fast_domain.invoke.service.get_task_tracking_settings",
            lambda: {
                "enable_tracking": True,
                "enable_message_logging": True,
                "check_duplicate": True,
                "block_without_psutil": True,
            },
        )
        monkeypatch.setattr("fast_domain.invoke.service.TaskLogManager", FakeTaskLogManager)
        monkeypatch.setattr("fast_domain.arq.dependencies.get_redis_pool", fake_get_redis_pool)
        monkeypatch.setattr(
            "fast_domain.arq.invoke_bridge.get_invoke_job_name",
            lambda task_name: f"invoke:{task_name}",
        )

        with pytest.raises(ConnectionError, match="redis unavailable"):
            await enqueue_invoke_task("sample.task")

        assert calls == [
            ("create", "sample.task", "queued"),
            ("update_error", 789, "ConnectionError", ""),
            ("finalize", 789),
        ]

    @pytest.mark.asyncio
    async def test_duplicate_allowed_helper_requires_item_scoped_task(
        self,
        monkeypatch,
    ):
        monkeypatch.setattr(
            "fast_domain.invoke.service.get_task_by_name",
            lambda _name: Mock(api_enabled=True, item_scoped=False),
        )

        with pytest.raises(ValueError, match="not item-scoped"):
            await enqueue_invoke_task_allowing_duplicate_task_log(
                "sample.task",
                asset_ids="1",
            )
