import asyncio

import pytest

from fast_domain.arq.invoke_bridge import (
    create_invoke_cron_task,
    create_invoke_job_task,
    register_invoke_task_crons,
    register_invoke_task_jobs,
    resolve_invoke_tasks,
)
from fast_domain.arq.worker_registry import WorkerRegistry
from fast_domain.invoke import task
from fast_domain.invoke.service import TaskExecutionResult


def test_register_invoke_task_crons_registers_only_tasks_with_metadata():
    @task(arq_cron={"hour": 3, "minute": 0})
    def cleanup(c):
        pass

    @task
    def regular(c):
        pass

    registry = WorkerRegistry()

    register_invoke_task_crons(
        registry,
        tasks=[
            ("ops.cleanup", cleanup),
            ("ops.regular", regular),
        ],
    )

    assert [cron_job.name for cron_job in registry.cron_jobs] == ["ops.cleanup"]
    assert registry.cron_jobs[0].hour == 3
    assert registry.cron_jobs[0].minute == 0


def test_register_invoke_task_jobs_passes_arq_job_metadata():
    @task(api_enabled=True, arq_job={"timeout": 900, "max_tries": 1})
    def long_running(c):
        pass

    @task(api_enabled=True)
    def regular(c):
        pass

    @task
    def internal(c):
        pass

    registry = WorkerRegistry()

    register_invoke_task_jobs(
        registry,
        tasks=[
            ("ops.long-running", long_running),
            ("ops.regular", regular),
            ("ops.internal", internal),
        ],
    )

    assert [job.name for job in registry.jobs] == [
        "invoke_task:ops.long-running",
        "invoke_task:ops.regular",
    ]
    assert registry.jobs[0].timeout == 900
    assert registry.jobs[0].max_tries == 1
    assert registry.jobs[1].timeout is None
    assert registry.jobs[1].max_tries is None


def test_resolve_invoke_tasks_uses_explicit_tasks_without_discovery(monkeypatch):
    explicit_tasks = [("ops.explicit", object())]

    def fail_if_called(package_names):
        raise AssertionError("task discovery should not run")

    monkeypatch.setattr(
        "fast_domain.arq.invoke_bridge.list_tasks_from_packages",
        fail_if_called,
    )

    assert resolve_invoke_tasks(tasks=explicit_tasks) == explicit_tasks


def test_resolve_invoke_tasks_requires_package_names_or_tasks():
    with pytest.raises(ValueError, match="package_names or tasks"):
        resolve_invoke_tasks()


@pytest.mark.asyncio
async def test_create_invoke_cron_task_executes_through_bridge(monkeypatch):
    @task(track=True, arq_cron={"minute": 0})
    def cleanup(c):
        pass

    def fake_execute(task_obj, *, task_name, kwargs, require_api_enabled, tracking_mode):
        assert task_obj is cleanup
        assert task_name == "ops.cleanup"
        assert kwargs == {}
        assert require_api_enabled is False
        assert tracking_mode == "task"
        return TaskExecutionResult(status="success", stdout="ok", task_log_id=1)

    monkeypatch.setattr("fast_domain.arq.invoke_bridge.execute_task_object", fake_execute)

    runner = create_invoke_cron_task("ops.cleanup", cleanup)
    result = await runner({})

    assert result["status"] == "success"
    assert result["stdout"] == "ok"
    assert result["task_log_id"] == 1


@pytest.mark.asyncio
async def test_create_invoke_job_task_marks_task_log_error_on_cancel(monkeypatch):
    @task(api_enabled=True)
    def api_task(c):
        pass

    def fake_execute(*args, **kwargs):
        raise asyncio.CancelledError()

    class FakeTaskLogManager:
        def __init__(self, settings):
            pass

        def update_error(self, task_log_id, exception, message):
            calls.append((task_log_id, type(exception).__name__, message))

        def finalize(self, task_log_id):
            calls.append(("finalize", task_log_id))

    calls = []

    monkeypatch.setattr("fast_domain.arq.invoke_bridge.execute_task_object", fake_execute)
    monkeypatch.setattr(
        "fast_domain.arq.invoke_bridge.TaskLogManager",
        FakeTaskLogManager,
    )
    monkeypatch.setattr(
        "fast_domain.arq.invoke_bridge.get_task_tracking_settings",
        lambda: {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,
        },
    )

    runner = create_invoke_job_task("ops.api-task", api_task)

    with pytest.raises(asyncio.CancelledError):
        await runner({}, task_log_id=123)

    assert calls == [
        (123, "CancelledError", "Arq invoke job was cancelled"),
        ("finalize", 123),
    ]
