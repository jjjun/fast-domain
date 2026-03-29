import pytest

from fast_domain.arq.invoke_bridge import create_invoke_cron_task, register_invoke_task_crons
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
