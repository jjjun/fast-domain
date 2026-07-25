import asyncio
import os
import signal
import sys
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from invoke import task as invoke_task

from fast_domain.invoke.execution_parameters import (
    InvalidTaskExecutionParametersError,
    normalize_scheduled_task_parameters,
    normalize_task_execution_parameters,
)
from fast_domain.invoke.manager import MESSAGE_TRUNCATED_MARKER
from fast_domain.invoke.metadata import TaskMetadata, TaskParameterMetadata
from fast_domain.invoke.registry import (
    clear_task_registry,
    get_task_registry,
)
from fast_domain.invoke.service import (
    SyncTaskConcurrencyLimitError,
    TaskExecutionResult,
    TaskNotApiEnabledError,
    TaskNotFoundError,
    enqueue_invoke_task,
    enqueue_invoke_task_allowing_duplicate_task_log,
    execute_invoke_task,
    execute_invoke_task_in_subprocess,
    execute_task_object,
    get_api_enabled_task_payloads,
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

        with (
            patch(
                "fast_domain.invoke.service.get_task_registry",
                return_value=snapshot,
            ),
            patch(
                "fast_domain.invoke.service.TaskLogManager.get_running_task_names",
            ) as mock_running,
        ):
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

        with (
            patch(
                "fast_domain.invoke.service.get_task_registry",
                return_value=snapshot,
            ),
            patch(
                "fast_domain.invoke.service.TaskLogManager.get_running_task_names",
                return_value={"cleanup"},
            ) as mock_running,
        ):
            payloads = get_api_enabled_task_payloads()

        mock_running.assert_called_once_with()
        assert [payload["is_running"] for payload in payloads] == [False, True]

    def test_get_api_enabled_task_payloads_returns_mutable_copies(self):
        snapshot = Mock()
        snapshot.api_metadata_payload = [
            TaskMetadata(
                name="backup",
                api_enabled=True,
                arq_cron={"hour": 3, "parameters": {"destination": "/backups"}},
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
        payloads[0]["arq_cron"]["parameters"]["destination"] = "/mutated"

        assert snapshot.api_metadata_payload[0]["name"] == "backup"
        assert snapshot.api_metadata_payload[0]["parameters"][0]["api_name"] == (
            "destination"
        )
        assert snapshot.api_metadata_payload[0]["arq_cron"] == {
            "hour": 3,
            "parameters": {"destination": "/backups"},
        }


class TestGetCronConfiguredTasks:
    def test_get_cron_configured_tasks_filters_tasks_with_arq_cron(self):
        snapshot = Mock()
        snapshot.cron_metadata = [
            TaskMetadata(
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
            TaskMetadata(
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

    def test_get_cron_configured_tasks_refreshes_registry_when_not_ready(self):
        snapshot = Mock()
        snapshot.cron_metadata = [
            TaskMetadata(
                name="tasks.cleanup-task-logs",
                doc="Cleanup task logs.",
                track=True,
                api_enabled=True,
                arq_cron={"hour": 12, "minute": 6},
            )
        ]

        clear_task_registry()
        try:
            with patch(
                "fast_domain.invoke.registry.build_task_registry",
                return_value=snapshot,
            ) as mock_build:
                tasks = get_cron_configured_tasks()

            cached_snapshot = get_task_registry()
        finally:
            clear_task_registry()

        mock_build.assert_called_once_with()
        assert cached_snapshot is snapshot
        assert tasks == [
            TaskMetadata(
                name="tasks.cleanup-task-logs",
                doc="Cleanup task logs.",
                track=True,
                api_enabled=True,
                arq_cron={"hour": 12, "minute": 6},
            )
        ]

    def test_get_cron_configured_tasks_uses_cached_registry_after_refresh(self):
        snapshot = Mock()
        snapshot.cron_metadata = [
            TaskMetadata(
                name="tasks.cleanup-task-logs",
                doc="Cleanup task logs.",
                track=True,
                api_enabled=True,
                arq_cron={"hour": 12, "minute": 6},
            )
        ]

        clear_task_registry()
        try:
            with patch(
                "fast_domain.invoke.registry.build_task_registry",
                return_value=snapshot,
            ) as mock_build:
                get_cron_configured_tasks()
                tasks = get_cron_configured_tasks()
        finally:
            clear_task_registry()

        mock_build.assert_called_once_with()
        assert tasks == [
            TaskMetadata(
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


class TestNormalizeTaskExecutionParameters:
    def test_known_parameters_are_copied_without_value_coercion(self):
        @invoke_task(iterable=["tags"])
        def sample(c, destination="/tmp", retries=0, ratio=1.5, force=False, tags=None):
            pass

        tags = ["nightly"]
        raw_parameters = {
            "destination": "/backups",
            "retries": 2,
            "ratio": 2,
            "force": True,
            "tags": tags,
        }

        normalized = normalize_task_execution_parameters(sample, raw_parameters)

        assert normalized == raw_parameters
        assert normalized is not raw_parameters
        assert normalized["tags"] is tags
        assert normalized["ratio"] == 2

    def test_unknown_parameters_raise_typed_error(self):
        @invoke_task
        def sample(c, destination="/tmp"):
            pass

        with pytest.raises(InvalidTaskExecutionParametersError) as exc_info:
            normalize_task_execution_parameters(
                sample,
                {"destination": "/backups", "extra": True},
            )

        assert exc_info.value.unknown_parameters == ["extra"]
        assert exc_info.value.allowed_parameters == ["destination"]
        assert "Unknown task execution parameter(s): extra" in str(exc_info.value)

    def test_empty_parameters_do_not_require_metadata_lookup(self):
        task = Mock()

        assert normalize_task_execution_parameters(task, {}) == {}
        task.get_arguments.assert_not_called()

    def test_omitted_parameters_normalize_to_empty_dict(self):
        assert normalize_task_execution_parameters(Mock(), None) == {}

    def test_non_mapping_parameters_raise_typed_error(self):
        with pytest.raises(InvalidTaskExecutionParametersError, match="JSON object"):
            normalize_task_execution_parameters(Mock(), ["destination"])

    def test_type_mismatches_raise_typed_error(self):
        @invoke_task
        def sample(c, destination="/tmp", retries=0, ratio=1.5, force=False):
            pass

        with pytest.raises(InvalidTaskExecutionParametersError) as exc_info:
            normalize_task_execution_parameters(
                sample,
                {
                    "destination": ["not", "a", "string"],
                    "retries": "2",
                    "ratio": True,
                    "force": "true",
                },
            )

        message = str(exc_info.value)
        assert "destination must be str, got list" in message
        assert "retries must be int, got str" in message
        assert "ratio must be float, got bool" in message
        assert "force must be bool, got str" in message

    def test_annotated_none_default_uses_annotation_for_value_validation(self):
        @invoke_task
        def sample(c, retention_days: int = None):
            pass

        normalized = normalize_task_execution_parameters(
            sample,
            {"retention_days": 30},
        )

        assert normalized == {"retention_days": 30}

    def test_nested_object_values_raise_typed_error(self):
        @invoke_task(iterable=["tags"])
        def sample(c, destination="/tmp", tags=None):
            pass

        with pytest.raises(InvalidTaskExecutionParametersError) as exc_info:
            normalize_task_execution_parameters(
                sample,
                {
                    "destination": {"path": "/backups"},
                    "tags": ["nightly", {"unsafe": True}],
                },
            )

        message = str(exc_info.value)
        assert "destination must not contain JSON object values" in message
        assert "tags must not contain JSON object values" in message

    def test_precomputed_allowed_names_still_validate_value_types(self):
        @invoke_task
        def sample(c, destination="/tmp"):
            pass

        normalized = normalize_task_execution_parameters(
            sample,
            {"destination": "/backups"},
            allowed_parameter_names={"destination"},
        )

        assert normalized == {"destination": "/backups"}


class TestNormalizeScheduledTaskParameters:
    def test_schedule_parameters_are_read_from_metadata(self):
        @invoke_task
        def sample(c, destination="/tmp"):
            pass

        normalized = normalize_scheduled_task_parameters(
            sample,
            {"minute": 0, "parameters": {"destination": "/backups"}},
            "arq_cron",
        )

        assert normalized == {"destination": "/backups"}

    def test_schedule_without_parameters_normalizes_to_empty_dict(self):
        assert (
            normalize_scheduled_task_parameters(Mock(), {"minute": 0}, "arq_cron") == {}
        )

    def test_unknown_schedule_parameters_raise_typed_error(self):
        @invoke_task
        def sample(c, destination="/tmp"):
            pass

        with pytest.raises(InvalidTaskExecutionParametersError) as exc_info:
            normalize_scheduled_task_parameters(
                sample,
                {"parameters": {"extra": True}},
                "arq_random",
            )

        assert exc_info.value.unknown_parameters == ["extra"]
        assert exc_info.value.allowed_parameters == ["destination"]

    def test_non_mapping_schedule_metadata_raises_typed_error(self):
        with pytest.raises(InvalidTaskExecutionParametersError, match="arq_cron"):
            normalize_scheduled_task_parameters(Mock(), ["parameters"], "arq_cron")


class TestExecuteInvokeTask:
    def test_execute_api_task_not_found(self):
        with patch("fast_domain.invoke.service.get_task_registry") as mock_registry:
            mock_registry.return_value.tasks_by_name = {}
            with pytest.raises(TaskNotFoundError):
                execute_invoke_task("nonexistent-task")

    def test_execute_api_task_api_not_enabled(self):
        with patch("fast_domain.invoke.service.get_task_by_name") as mock_get:
            mock_task = Mock(resource_keys=())
            mock_task.api_enabled = False
            mock_task.should_track = False
            mock_get.return_value = mock_task

            with pytest.raises(TaskNotApiEnabledError):
                execute_invoke_task("disabled-task")

    def test_execute_api_task_success_basic(self):
        with (
            patch("fast_domain.invoke.service.get_task_by_name") as mock_get,
            patch("fast_domain.invoke.service.Context") as mock_context,
        ):
            mock_task = Mock(resource_keys=())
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
        with (
            patch("fast_domain.invoke.service.get_task_by_name") as mock_get,
            patch("fast_domain.invoke.service.Context") as mock_context,
        ):
            mock_task = Mock(resource_keys=())
            mock_task.api_enabled = True
            mock_task.should_track = False
            mock_task.body = Mock(side_effect=RuntimeError("Database error"))
            mock_get.return_value = mock_task
            mock_context.return_value = Mock()

            result = execute_invoke_task("test-task")

        assert result.status == "error"
        assert result.error_type == "RuntimeError"
        assert "Database error" in result.error_message

    def test_execute_api_async_task_error_is_recorded(self):
        with (
            patch("fast_domain.invoke.service.get_task_by_name") as mock_get,
            patch("fast_domain.invoke.service.Context") as mock_context,
        ):
            @invoke_task
            async def failing_task(c):
                raise RuntimeError("Database error")

            failing_task.api_enabled = True
            failing_task.should_track = False
            mock_get.return_value = failing_task
            mock_context.return_value = Mock()

            result = execute_invoke_task("test-task")

        assert result.status == "error"
        assert result.error_type == "RuntimeError"
        assert "Database error" in result.error_message

    @pytest.mark.skipif(os.name == "nt", reason="SIGTERM handlers are unavailable on Windows")
    def test_execute_async_task_receives_cancelled_error_on_sigterm(self):
        cleanup_complete = False

        @invoke_task
        async def cancellable_task(c):
            nonlocal cleanup_complete
            try:
                os.kill(os.getpid(), signal.SIGTERM)
                await asyncio.sleep(1)
            finally:
                cleanup_complete = True

        result = execute_task_object(
            cancellable_task,
            task_name="cancellable-task",
            require_api_enabled=False,
            tracking_mode="task",
        )

        assert cleanup_complete is True
        assert result.status == "error"
        assert result.error_type == "CancelledError"

    def test_execute_api_task_system_exit_is_normalized_to_error(self):
        with (
            patch("fast_domain.invoke.service.get_task_by_name") as mock_get,
            patch("fast_domain.invoke.service.Context") as mock_context,
        ):
            mock_task = Mock(resource_keys=())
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
        with (
            patch("fast_domain.invoke.service.get_task_by_name") as mock_get,
            patch("fast_domain.invoke.service.Context") as mock_context,
            patch(
                "fast_domain.invoke.service.get_task_tracking_settings",
                return_value={
                    "enable_tracking": False,
                    "enable_message_logging": True,
                    "check_duplicate": True,
                    "block_without_psutil": True,
                },
            ),
        ):
            mock_task = Mock(resource_keys=())
            mock_task.api_enabled = True
            mock_task.should_track = True
            mock_task.body = Mock(return_value=None)
            mock_get.return_value = mock_task
            mock_context.return_value = Mock()

            result = execute_invoke_task("tracked-task")

        assert result.status == "success"
        assert result.task_log_id is None

    def test_execute_api_task_forwards_known_parameters_without_coercion(
        self,
        monkeypatch,
    ):
        captured = {}

        @invoke_task(iterable=["tags"])
        def sample(c, destination=None, tags=None):
            captured["destination"] = destination
            captured["tags"] = tags

        sample.api_enabled = True
        sample.should_track = False
        tags = ["nightly"]

        monkeypatch.setattr(
            "fast_domain.invoke.service.get_task_by_name",
            lambda _name: sample,
        )
        monkeypatch.setattr(
            "fast_domain.invoke.service.get_task_tracking_settings",
            lambda: {
                "enable_tracking": False,
                "enable_message_logging": True,
                "check_duplicate": True,
                "block_without_psutil": True,
            },
        )

        result = execute_invoke_task(
            "sample.task",
            destination="/backups",
            tags=tags,
        )

        assert result.status == "success"
        assert captured == {"destination": "/backups", "tags": tags}
        assert captured["tags"] is tags

    def test_execute_api_task_rejects_unknown_parameters(self, monkeypatch):
        @invoke_task
        def sample(c, destination=None):
            pass

        sample.api_enabled = True
        monkeypatch.setattr(
            "fast_domain.invoke.service.get_task_by_name",
            lambda _name: sample,
        )

        with pytest.raises(InvalidTaskExecutionParametersError):
            execute_invoke_task("sample.task", unknown=True)

    def test_execute_api_task_truncates_sync_response_output(self, monkeypatch):
        @invoke_task
        def noisy(c):
            print("out-" + ("o" * 100) + "-end")
            print("err-" + ("e" * 100) + "-end", file=sys.stderr)

        noisy.api_enabled = True
        monkeypatch.setattr(
            "fast_domain.invoke.service.get_task_by_name",
            lambda _name: noisy,
        )
        monkeypatch.setattr(
            "fast_domain.invoke.service.get_task_tracking_settings",
            lambda: {
                "enable_tracking": False,
                "enable_message_logging": True,
                "max_stored_message_chars": 64,
                "check_duplicate": True,
                "block_without_psutil": True,
            },
        )

        result = execute_invoke_task("noisy.task")

        assert result.status == "success"
        assert len(result.stdout) == 64
        assert len(result.stderr) == 64
        assert MESSAGE_TRUNCATED_MARKER in result.stdout
        assert MESSAGE_TRUNCATED_MARKER in result.stderr
        assert result.stdout.startswith("out-")
        assert result.stderr.startswith("err-")
        assert result.stdout.endswith("-end\n")
        assert result.stderr.endswith("-end\n")

    def test_execute_api_task_redacts_sync_response_fields(self, monkeypatch):
        @invoke_task
        def noisy_failure(c):
            print("password=stdout-secret")
            print("Authorization: Bearer stderr-secret", file=sys.stderr)
            raise RuntimeError("token=error-secret")

        noisy_failure.api_enabled = True
        monkeypatch.setattr(
            "fast_domain.invoke.service.get_task_by_name",
            lambda _name: noisy_failure,
        )
        monkeypatch.setattr(
            "fast_domain.invoke.service.get_task_tracking_settings",
            lambda: {
                "enable_tracking": False,
                "enable_message_logging": True,
                "max_stored_message_chars": 1024,
                "check_duplicate": True,
                "block_without_psutil": True,
            },
        )

        result = execute_invoke_task("noisy.failure")

        assert result.status == "error"
        assert "stdout-secret" not in result.stdout
        assert "stderr-secret" not in result.stderr
        assert "error-secret" not in result.error_message
        assert "password=[REDACTED]" in result.stdout
        assert "Authorization: Bearer [REDACTED]" in result.stderr
        assert "token=[REDACTED]" in result.error_message

    def test_execute_api_task_redacts_secret_split_across_writes(self, monkeypatch):
        @invoke_task
        def split_secret(c):
            sys.stdout.write("password=")
            sys.stdout.write("split-secret")

        split_secret.api_enabled = True
        monkeypatch.setattr(
            "fast_domain.invoke.service.get_task_by_name",
            lambda _name: split_secret,
        )

        result = execute_invoke_task("split.secret")

        assert "split-secret" not in result.stdout
        assert result.stdout == "password=[REDACTED]"

    @pytest.mark.asyncio
    async def test_sync_subprocess_uses_configured_timeout(self, monkeypatch):
        @invoke_task
        def sample(c):
            pass

        sample.api_enabled = True
        calls = []

        async def fake_execute(task, **kwargs):
            calls.append((task, kwargs))
            return TaskExecutionResult(status="success")

        monkeypatch.setattr(
            "fast_domain.invoke.service.get_task_by_name",
            lambda _name: sample,
        )
        monkeypatch.setattr(
            "fast_domain.invoke.subprocess_runner.execute_task_in_subprocess",
            fake_execute,
        )
        monkeypatch.setattr(
            "fast_domain.invoke.service.config.tasks.sync_timeout_seconds",
            12.5,
        )

        result = await execute_invoke_task_in_subprocess("sample")

        assert result.status == "success"
        assert calls[0][1]["timeout_seconds"] == 12.5

    @pytest.mark.asyncio
    async def test_sync_concurrency_quota_is_checked_before_subprocess_start(
        self,
        monkeypatch,
    ):
        @invoke_task
        def sample(c):
            pass

        sample.api_enabled = True
        started = asyncio.Event()
        release = asyncio.Event()
        call_count = 0

        async def fake_execute(task, **kwargs):
            nonlocal call_count
            call_count += 1
            started.set()
            await release.wait()
            return TaskExecutionResult(status="success")

        monkeypatch.setattr(
            "fast_domain.invoke.service.get_task_by_name",
            lambda _name: sample,
        )
        monkeypatch.setattr(
            "fast_domain.invoke.subprocess_runner.execute_task_in_subprocess",
            fake_execute,
        )
        monkeypatch.setattr(
            "fast_domain.invoke.service.config.tasks.sync_max_concurrency",
            1,
        )

        first = asyncio.create_task(execute_invoke_task_in_subprocess("sample"))
        await started.wait()
        with pytest.raises(SyncTaskConcurrencyLimitError):
            await execute_invoke_task_in_subprocess("sample")
        release.set()
        await first

        assert call_count == 1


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

            def create(self, task_name, *, status, resource_keys):
                assert task_name == "assets.youtube.download"
                assert status == "queued"
                assert resource_keys == ()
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

        @invoke_task
        def download(c, asset_ids, force=False):
            pass

        download.api_enabled = True
        download.item_scoped = True

        task = download
        monkeypatch.setattr(
            "fast_domain.invoke.service.get_task_by_name", lambda _name: task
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
        monkeypatch.setattr(
            "fast_domain.invoke.service.TaskLogManager", FakeTaskLogManager
        )
        monkeypatch.setattr(
            "fast_domain.arq.dependencies.get_redis_pool", fake_get_redis_pool
        )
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

            def create(self, task_name, *, status, resource_keys):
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

        @invoke_task
        def sample(c, allow_duplicate=False):
            pass

        sample.api_enabled = True

        monkeypatch.setattr(
            "fast_domain.invoke.service.get_task_by_name",
            lambda _name: sample,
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
        monkeypatch.setattr(
            "fast_domain.invoke.service.TaskLogManager", FakeTaskLogManager
        )
        monkeypatch.setattr(
            "fast_domain.arq.dependencies.get_redis_pool", fake_get_redis_pool
        )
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

            def create(self, task_name, *, status, resource_keys):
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
            lambda _name: Mock(api_enabled=True, resource_keys=()),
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
        monkeypatch.setattr(
            "fast_domain.invoke.service.TaskLogManager", FakeTaskLogManager
        )
        monkeypatch.setattr(
            "fast_domain.arq.dependencies.get_redis_pool", fake_get_redis_pool
        )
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
