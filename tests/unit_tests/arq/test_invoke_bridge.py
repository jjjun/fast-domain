import asyncio
import json
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from random import Random
from types import SimpleNamespace

import psutil
import pytest

from fast_domain.arq.invoke_bridge import (
    create_invoke_cron_task,
    create_invoke_job_task,
    create_invoke_random_planner_task,
    create_invoke_random_task,
    get_invoke_random_job_name,
    get_invoke_random_planner_name,
    register_invoke_task_crons,
    register_invoke_task_jobs,
    register_invoke_task_random,
    resolve_invoke_tasks,
)
from fast_domain.arq.worker_registry import WorkerRegistry
from fast_domain.invoke import task
from fast_domain.invoke.invoke_runner import _resolve_task
from fast_domain.invoke.service import TaskExecutionResult
from fast_domain.invoke.subprocess_runner import (
    InvokeSubprocessError,
    ProcessIdentity,
    _run_via_async_subprocess,
    _run_via_thread_subprocess,
    execute_task_in_subprocess,
    get_subprocess_process_group_kwargs,
    get_task_ref,
    kill_process_group,
    kill_windows_process_tree,
    mark_task_log_cancelled,
    terminate_process_group,
)


@task
def module_fallback_task(c):
    pass


def psutil_stub(process_factory):
    return SimpleNamespace(
        Process=process_factory,
        Error=psutil.Error,
        NoSuchProcess=psutil.NoSuchProcess,
        AccessDenied=psutil.AccessDenied,
    )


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


def test_register_invoke_task_crons_falls_back_to_arq_job_metadata():
    @task(
        arq_job={"timeout": 900, "max_tries": 1},
        arq_cron={"hour": 3, "minute": 0},
    )
    def long_running(c):
        pass

    registry = WorkerRegistry()

    register_invoke_task_crons(
        registry,
        tasks=[("ops.long-running", long_running)],
    )

    assert registry.cron_jobs[0].timeout == 900
    assert registry.cron_jobs[0].max_tries == 1


def test_register_invoke_task_crons_prefers_arq_cron_metadata():
    @task(
        arq_job={"timeout": 900, "max_tries": 1},
        arq_cron={"hour": 3, "minute": 0, "timeout": 1200, "max_tries": 2},
    )
    def long_running(c):
        pass

    registry = WorkerRegistry()

    register_invoke_task_crons(
        registry,
        tasks=[("ops.long-running", long_running)],
    )

    assert registry.cron_jobs[0].timeout == 1200
    assert registry.cron_jobs[0].max_tries == 2


def test_register_invoke_task_crons_skips_invalid_parameters_and_logs_error(caplog):
    @task(arq_cron={"minute": 0, "parameters": {"mode": 1}})
    def cleanup(c, mode="incremental"):
        pass

    @task(arq_cron={"minute": 15})
    def healthy(c):
        pass

    registry = WorkerRegistry()

    register_invoke_task_crons(
        registry,
        tasks=[("ops.cleanup", cleanup), ("ops.healthy", healthy)],
    )

    assert [cron_job.name for cron_job in registry.cron_jobs] == ["ops.healthy"]
    assert "Skipping arq_cron registration for task ops.cleanup" in caplog.text
    assert "mode must be str, got int" in caplog.text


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
    assert [job.scheduled_origin for job in registry.jobs] == [False, False]
    assert registry.jobs[0].timeout == 900
    assert registry.jobs[0].max_tries == 1
    assert registry.jobs[1].timeout is None
    assert registry.jobs[1].max_tries is None


def test_register_invoke_task_jobs_warns_when_only_arq_cron_has_timeout(caplog):
    @task(
        api_enabled=True,
        arq_cron={"hour": 3, "timeout": 900},
        resource="remote-browser",
        resource_policy="remote_fail_closed",
    )
    def remote(c):
        pass

    registry = WorkerRegistry()

    register_invoke_task_jobs(registry, tasks=[("ops.remote", remote)])

    assert (
        "remote_fail_closed task ops.remote API job executions have no explicit ARQ timeout"
        in caplog.text
    )
    assert "300-second default applies" in caplog.text


def test_register_invoke_task_jobs_does_not_warn_with_arq_job_timeout(caplog):
    @task(
        api_enabled=True,
        arq_job={"timeout": 900},
        resource="remote-browser",
        resource_policy="remote_fail_closed",
    )
    def remote(c):
        pass

    register_invoke_task_jobs(WorkerRegistry(), tasks=[("ops.remote", remote)])

    assert not caplog.records


@pytest.mark.parametrize(
    ("arq_job", "arq_cron", "warns"),
    [
        ({}, {"hour": 3}, True),
        ({"timeout": 900}, {"hour": 3}, False),
        ({"timeout": 900}, {"hour": 3, "timeout": 1200}, False),
    ],
)
def test_register_invoke_task_crons_warns_for_effective_timeout(
    caplog, arq_job, arq_cron, warns
):
    @task(
        arq_job=arq_job,
        arq_cron=arq_cron,
        resource="remote-browser",
        resource_policy="remote_fail_closed",
    )
    def remote(c):
        pass

    register_invoke_task_crons(WorkerRegistry(), tasks=[("ops.remote", remote)])

    if warns:
        assert (
            "remote_fail_closed task ops.remote cron executions have no explicit ARQ timeout"
            in caplog.text
        )
    else:
        assert not caplog.records


def test_invoke_runner_names_are_sanitized_without_changing_prefixes():
    @task(api_enabled=True)
    def scheduled_task(c):
        pass

    task_name = "ops.scheduled-task"

    assert create_invoke_job_task(task_name, scheduled_task).__name__ == (
        "invoke_job_ops_scheduled_task"
    )
    assert create_invoke_cron_task(task_name, scheduled_task).__name__ == (
        "invoke_cron_ops_scheduled_task"
    )
    assert create_invoke_random_task(task_name, scheduled_task).__name__ == (
        "invoke_random_ops_scheduled_task"
    )
    assert (
        create_invoke_random_planner_task(
            task_name,
            {"runs": 1, "window": "1d"},
        ).__name__
        == "invoke_random_planner_ops_scheduled_task"
    )


def test_register_invoke_task_random_registers_deferred_job_and_planner_cron():
    @task(arq_random={"runs": 5, "window": "12h"})
    def random_task(c):
        pass

    @task
    def regular(c):
        pass

    registry = WorkerRegistry()

    register_invoke_task_random(
        registry,
        tasks=[
            ("ops.random-task", random_task),
            ("ops.regular", regular),
        ],
    )

    assert [job.name for job in registry.jobs] == [
        "invoke_random_task:ops.random-task",
    ]
    assert registry.jobs[0].scheduled_origin is True
    assert [cron_job.name for cron_job in registry.cron_jobs] == [
        "invoke_random_planner:ops.random-task",
    ]
    assert registry.cron_jobs[0].hour == {0, 12}
    assert registry.cron_jobs[0].minute == 0


def test_register_invoke_task_random_always_warns_for_remote_fail_closed(caplog):
    @task(
        arq_job={"timeout": 900},
        arq_random={"runs": 5, "window": "12h"},
        resource="remote-browser",
        resource_policy="remote_fail_closed",
    )
    def remote(c):
        pass

    register_invoke_task_random(WorkerRegistry(), tasks=[("ops.remote", remote)])

    assert (
        "remote_fail_closed task ops.remote arq_random executions do not take a timeout"
        in caplog.text
    )
    assert "300-second default applies" in caplog.text


def test_register_invoke_task_paths_do_not_warn_without_remote_fail_closed(caplog):
    @task(
        api_enabled=True,
        arq_cron={"hour": 3},
    )
    def cron_task(c):
        pass

    @task(arq_random={"runs": 5, "window": "12h"})
    def random_task(c):
        pass

    register_invoke_task_jobs(WorkerRegistry(), tasks=[("ops.cron", cron_task)])
    register_invoke_task_crons(WorkerRegistry(), tasks=[("ops.cron", cron_task)])
    register_invoke_task_random(WorkerRegistry(), tasks=[("ops.random", random_task)])

    assert not caplog.records


def test_register_invoke_task_random_skips_invalid_parameters_and_logs_error(caplog):
    @task(arq_random={"runs": 5, "window": "12h", "parameters": {"mode": 1}})
    def random_task(c, mode="incremental"):
        pass

    @task(arq_random={"runs": 1, "window": "1d"})
    def healthy(c):
        pass

    registry = WorkerRegistry()

    register_invoke_task_random(
        registry,
        tasks=[("ops.random-task", random_task), ("ops.healthy", healthy)],
    )

    assert [job.name for job in registry.jobs] == ["invoke_random_task:ops.healthy"]
    assert [cron_job.name for cron_job in registry.cron_jobs] == [
        "invoke_random_planner:ops.healthy"
    ]
    assert "Skipping arq_random registration for task ops.random-task" in caplog.text
    assert "mode must be str, got int" in caplog.text


@pytest.mark.asyncio
async def test_register_invoke_task_random_passes_parameters_to_planner():
    @task(arq_random={"runs": 2, "window": "1d", "parameters": {"mode": "full"}})
    def random_task(c, mode="incremental"):
        pass

    class FakeRedis:
        def __init__(self):
            self.calls = []

        async def enqueue_job(self, job_name, **kwargs):
            self.calls.append({"job_name": job_name, **kwargs})
            return SimpleNamespace(job_id=kwargs["_job_id"])

    registry = WorkerRegistry()
    register_invoke_task_random(
        registry,
        tasks=[("ops.random-task", random_task)],
    )

    redis = FakeRedis()
    await registry.cron_jobs[0].func({"redis": redis})

    assert [call["kwargs"] for call in redis.calls] == [
        {"mode": "full"},
        {"mode": "full"},
    ]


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


def test_invoke_runner_resolves_task_from_body_reference(monkeypatch):
    def fail_if_called():
        raise AssertionError("task discovery should not run")

    monkeypatch.setattr(
        "fast_domain.invoke.invoke_runner.list_tasks_from_config",
        fail_if_called,
    )

    resolved = _resolve_task(
        {
            "task_name": "ops.module-fallback-task",
            "task_ref": get_task_ref(module_fallback_task),
        }
    )

    assert resolved is module_fallback_task


def test_invoke_runner_resolves_task_without_ref_from_discovery(monkeypatch):
    @task
    def discovered_task(c):
        pass

    calls = []

    def list_tasks():
        calls.append("discovery")
        return [("ops.discovered-task", discovered_task)]

    monkeypatch.setattr(
        "fast_domain.invoke.invoke_runner.list_tasks_from_config",
        list_tasks,
    )

    resolved = _resolve_task({"task_name": "ops.discovered-task"})

    assert resolved is discovered_task
    assert calls == ["discovery"]


def test_invoke_runner_falls_back_to_discovery_for_stale_task_ref(monkeypatch):
    @task
    def discovered_task(c):
        pass

    calls = []

    def list_tasks():
        calls.append("discovery")
        return [("ops.discovered-task", discovered_task)]

    monkeypatch.setattr(
        "fast_domain.invoke.invoke_runner.list_tasks_from_config",
        list_tasks,
    )

    resolved = _resolve_task(
        {
            "task_name": "ops.discovered-task",
            "task_ref": get_task_ref(module_fallback_task),
        }
    )

    assert resolved is discovered_task
    assert calls == ["discovery"]


@pytest.mark.asyncio
async def test_create_invoke_cron_task_executes_through_bridge(monkeypatch):
    @task(track=True, arq_cron={"minute": 0})
    def cleanup(c):
        pass

    async def fake_execute(
        task_obj,
        *,
        task_name,
        kwargs,
        require_api_enabled,
        tracking_mode,
        task_log_option_json,
    ):
        assert task_obj is cleanup
        assert task_name == "ops.cleanup"
        assert kwargs == {}
        assert require_api_enabled is False
        assert tracking_mode == "task"
        assert task_log_option_json == {"execution_origin": "arq_cron"}
        return TaskExecutionResult(status="success", stdout="ok", task_log_id=1)

    monkeypatch.setattr(
        "fast_domain.arq.invoke_bridge.execute_task_in_subprocess",
        fake_execute,
    )

    runner = create_invoke_cron_task("ops.cleanup", cleanup)
    result = await runner({})

    assert result["status"] == "success"
    assert result["stdout"] == "ok"
    assert result["task_log_id"] == 1


@pytest.mark.asyncio
async def test_create_invoke_job_task_passes_arq_timeout_to_subprocess(monkeypatch):
    @task(api_enabled=True, arq_job={"timeout": 900})
    def long_running(c):
        pass

    async def fake_execute(
        task_obj,
        *,
        task_name,
        kwargs,
        require_api_enabled,
        tracking_mode,
        task_log_id,
        timeout_seconds,
    ):
        assert task_obj is long_running
        assert task_name == "ops.long-running"
        assert kwargs == {}
        assert require_api_enabled is True
        assert tracking_mode == "api"
        assert task_log_id == 123
        assert timeout_seconds == 900
        return TaskExecutionResult(status="success", stdout="ok", task_log_id=123)

    monkeypatch.setattr(
        "fast_domain.arq.invoke_bridge.execute_task_in_subprocess",
        fake_execute,
    )

    runner = create_invoke_job_task("ops.long-running", long_running)
    result = await runner({}, task_log_id=123)

    assert result["status"] == "success"


@pytest.mark.asyncio
async def test_register_invoke_task_crons_passes_parameters_to_runner(monkeypatch):
    @task(track=True, arq_cron={"minute": 0, "parameters": {"retention_days": 30}})
    def cleanup(c, retention_days=7):
        pass

    async def fake_execute(
        task_obj,
        *,
        task_name,
        kwargs,
        require_api_enabled,
        tracking_mode,
        task_log_option_json,
    ):
        assert task_obj is cleanup
        assert task_name == "ops.cleanup"
        assert kwargs == {"retention_days": 30}
        assert require_api_enabled is False
        assert tracking_mode == "task"
        assert task_log_option_json == {"execution_origin": "arq_cron"}
        return TaskExecutionResult(status="success", stdout="ok", task_log_id=1)

    monkeypatch.setattr(
        "fast_domain.arq.invoke_bridge.execute_task_in_subprocess",
        fake_execute,
    )

    registry = WorkerRegistry()
    register_invoke_task_crons(
        registry,
        tasks=[("ops.cleanup", cleanup)],
    )

    result = await registry.cron_jobs[0].func({})

    assert result["status"] == "success"


@pytest.mark.asyncio
async def test_register_invoke_task_crons_passes_resolved_timeout_to_runner(
    monkeypatch,
):
    @task(
        track=True,
        arq_job={"timeout": 900},
        arq_cron={"minute": 0, "timeout": 1200},
    )
    def cleanup(c):
        pass

    async def fake_execute(
        task_obj,
        *,
        task_name,
        kwargs,
        require_api_enabled,
        tracking_mode,
        timeout_seconds,
        task_log_option_json,
    ):
        assert task_obj is cleanup
        assert task_name == "ops.cleanup"
        assert kwargs == {}
        assert require_api_enabled is False
        assert tracking_mode == "task"
        assert timeout_seconds == 1200
        assert task_log_option_json == {"execution_origin": "arq_cron"}
        return TaskExecutionResult(status="success", stdout="ok", task_log_id=1)

    monkeypatch.setattr(
        "fast_domain.arq.invoke_bridge.execute_task_in_subprocess",
        fake_execute,
    )

    registry = WorkerRegistry()
    register_invoke_task_crons(
        registry,
        tasks=[("ops.cleanup", cleanup)],
    )

    result = await registry.cron_jobs[0].func({})

    assert result["status"] == "success"


@pytest.mark.asyncio
async def test_create_invoke_random_task_executes_through_bridge(monkeypatch):
    @task(track=True, arq_random={"runs": 2, "window": "1d"})
    def scattered(c):
        pass

    async def fake_execute(
        task_obj,
        *,
        task_name,
        kwargs,
        require_api_enabled,
        tracking_mode,
    ):
        assert task_obj is scattered
        assert task_name == "ops.scattered"
        assert kwargs == {}
        assert require_api_enabled is False
        assert tracking_mode == "task"
        return TaskExecutionResult(status="success", stdout="ok", task_log_id=2)

    monkeypatch.setattr(
        "fast_domain.arq.invoke_bridge.execute_task_in_subprocess",
        fake_execute,
    )

    runner = create_invoke_random_task("ops.scattered", scattered)
    result = await runner({})

    assert result["status"] == "success"
    assert result["stdout"] == "ok"
    assert result["task_log_id"] == 2


@pytest.mark.asyncio
async def test_create_invoke_random_task_passes_kwargs_to_bridge(monkeypatch):
    @task(track=True, arq_random={"runs": 2, "window": "1d"})
    def scattered(c, mode="incremental"):
        pass

    async def fake_execute(
        task_obj,
        *,
        task_name,
        kwargs,
        require_api_enabled,
        tracking_mode,
    ):
        assert task_obj is scattered
        assert task_name == "ops.scattered"
        assert kwargs == {"mode": "full"}
        assert require_api_enabled is False
        assert tracking_mode == "task"
        return TaskExecutionResult(status="success", stdout="ok", task_log_id=2)

    monkeypatch.setattr(
        "fast_domain.arq.invoke_bridge.execute_task_in_subprocess",
        fake_execute,
    )

    runner = create_invoke_random_task("ops.scattered", scattered)
    result = await runner({}, kwargs={"mode": "full"})

    assert result["status"] == "success"


@pytest.mark.asyncio
async def test_create_invoke_random_planner_enqueues_deferred_jobs():
    class FakeRedis:
        def __init__(self):
            self.calls = []

        async def enqueue_job(self, job_name, **kwargs):
            self.calls.append({"job_name": job_name, **kwargs})
            return SimpleNamespace(job_id=kwargs["_job_id"])

    redis = FakeRedis()
    planner = create_invoke_random_planner_task(
        "ops.random-task",
        {"runs": 3, "window": "1d"},
        rng=Random(1),
        now_factory=lambda: datetime(2026, 6, 25, 0, 0, tzinfo=timezone.utc),
    )

    result = await planner({"redis": redis})

    assert result["task_name"] == "ops.random-task"
    assert result["window_key"] == "20260625T000000Z"
    assert len(redis.calls) == 3
    assert [call["job_name"] for call in redis.calls] == [
        get_invoke_random_job_name("ops.random-task"),
        get_invoke_random_job_name("ops.random-task"),
        get_invoke_random_job_name("ops.random-task"),
    ]
    assert [call["_job_id"] for call in redis.calls] == [
        "ops.random-task:20260625T000000Z:0",
        "ops.random-task:20260625T000000Z:1",
        "ops.random-task:20260625T000000Z:2",
    ]
    assert all(0 <= call["_defer_by"] < 86400 for call in redis.calls)


@pytest.mark.asyncio
async def test_create_invoke_random_planner_enqueues_configured_parameters():
    class FakeRedis:
        def __init__(self):
            self.calls = []

        async def enqueue_job(self, job_name, **kwargs):
            self.calls.append({"job_name": job_name, **kwargs})
            return SimpleNamespace(job_id=kwargs["_job_id"])

    redis = FakeRedis()
    planner = create_invoke_random_planner_task(
        "ops.random-task",
        {"runs": 2, "window": "1d"},
        parameters={"mode": "full"},
        rng=Random(1),
        now_factory=lambda: datetime(2026, 6, 25, 0, 0, tzinfo=timezone.utc),
    )

    await planner({"redis": redis})

    assert [call["kwargs"] for call in redis.calls] == [
        {"mode": "full"},
        {"mode": "full"},
    ]
    assert [call["_job_id"] for call in redis.calls] == [
        "ops.random-task:20260625T000000Z:0",
        "ops.random-task:20260625T000000Z:1",
    ]


@pytest.mark.asyncio
async def test_create_invoke_random_planner_uses_stable_ids_for_reruns():
    class DedupRedis:
        def __init__(self):
            self.job_ids = set()
            self.enqueued_count = 0

        async def enqueue_job(self, job_name, **kwargs):
            if kwargs["_job_id"] in self.job_ids:
                return None
            self.job_ids.add(kwargs["_job_id"])
            self.enqueued_count += 1
            return SimpleNamespace(job_id=kwargs["_job_id"])

    redis = DedupRedis()
    planner = create_invoke_random_planner_task(
        "ops.random-task",
        {"runs": 2, "window": "1d"},
        rng=Random(1),
        now_factory=lambda: datetime(2026, 6, 25, 1, 30, tzinfo=timezone.utc),
    )

    await planner({"redis": redis})
    await planner({"redis": redis})

    assert redis.enqueued_count == 2
    assert redis.job_ids == {
        "ops.random-task:20260625T000000Z:0",
        "ops.random-task:20260625T000000Z:1",
    }


def test_random_job_and_planner_names_are_separate():
    assert get_invoke_random_job_name("ops.random-task") == (
        "invoke_random_task:ops.random-task"
    )
    assert get_invoke_random_planner_name("ops.random-task") == (
        "invoke_random_planner:ops.random-task"
    )


@pytest.mark.asyncio
async def test_create_invoke_job_task_marks_task_log_error_on_cancel(monkeypatch):
    @task(api_enabled=True)
    def api_task(c):
        pass

    async def fake_execute(*args, **kwargs):
        raise asyncio.CancelledError()

    class FakeTaskLogManager:
        def __init__(self, settings):
            pass

        def update_error(self, task_log_id, exception, message):
            calls.append((task_log_id, type(exception).__name__, message))

        def record_cancellation(self, task_log_id, *, timed_out):
            calls.append(("cancellation", task_log_id, timed_out))

        def finalize(self, task_log_id):
            calls.append(("finalize", task_log_id))

    calls = []

    monkeypatch.setattr(
        "fast_domain.arq.invoke_bridge.execute_task_in_subprocess",
        fake_execute,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.TaskLogManager",
        FakeTaskLogManager,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.get_task_tracking_settings",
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
        ("cancellation", 123, False),
        ("finalize", 123),
    ]


def test_subprocess_timeout_records_deterministic_metadata(monkeypatch):
    class FakeTaskLogManager:
        def __init__(self, settings):
            pass

        def update_error(self, task_log_id, exception, message):
            calls.append((task_log_id, type(exception).__name__, message))

        def record_cancellation(self, task_log_id, *, timed_out):
            calls.append(("cancellation", task_log_id, timed_out))

        def record_timeout(self, task_log_id, timeout_seconds):
            calls.append(("timeout", task_log_id, timeout_seconds))

        def finalize(self, task_log_id):
            calls.append(("finalize", task_log_id))

    calls = []
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.TaskLogManager",
        FakeTaskLogManager,
    )

    mark_task_log_cancelled(123, asyncio.TimeoutError(), timeout_seconds=12.5)

    assert calls == [
        (123, "TimeoutError", "Invoke task timed out after 12.5 seconds"),
        ("cancellation", 123, True),
        ("timeout", 123, 12.5),
        ("finalize", 123),
    ]


def test_subprocess_cancellation_records_marker_without_declared_timeout(
    monkeypatch,
):
    class FakeTaskLogManager:
        def __init__(self, settings):
            pass

        def update_error(self, task_log_id, exception, message):
            calls.append((task_log_id, type(exception).__name__, message))

        def record_cancellation(self, task_log_id, *, timed_out):
            calls.append(("cancellation", task_log_id, timed_out))

        def finalize(self, task_log_id):
            calls.append(("finalize", task_log_id))

    calls = []
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.TaskLogManager",
        FakeTaskLogManager,
    )

    mark_task_log_cancelled(123, asyncio.CancelledError())

    assert calls == [
        (123, "CancelledError", "Arq invoke job was cancelled"),
        ("cancellation", 123, False),
        ("finalize", 123),
    ]


@pytest.mark.asyncio
async def test_subprocess_runner_uses_private_ipc_directory(
    monkeypatch,
    tmp_path,
):
    @task
    def private_ipc_task(c):
        pass

    private_dir = tmp_path / "invoke-ipc"
    seen_paths = {}

    def fake_mkdtemp(*, prefix):
        assert prefix == "fast-domain-invoke-"
        private_dir.mkdir()
        return str(private_dir)

    class FakeProcess:
        returncode = 0

        async def communicate(self):
            return b"", b""

    async def fake_create_subprocess_exec(*args, **kwargs):
        input_path = Path(args[args.index("--input") + 1])
        output_path = Path(args[args.index("--output") + 1])
        payload = json.loads(input_path.read_text(encoding="utf-8"))
        task_log_id_path = Path(payload["task_log_id_file"])
        output_path.write_text(
            json.dumps(TaskExecutionResult(status="success").to_dict()),
            encoding="utf-8",
        )
        seen_paths.update(
            {
                "input": input_path,
                "task_log_id": task_log_id_path,
                "output": output_path,
                "process_group_kwargs": {
                    key: kwargs[key]
                    for key in ("creationflags", "start_new_session")
                    if key in kwargs
                },
            }
        )
        return FakeProcess()

    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.tempfile.mkdtemp",
        fake_mkdtemp,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.asyncio.create_subprocess_exec",
        fake_create_subprocess_exec,
    )

    result = await execute_task_in_subprocess(
        private_ipc_task,
        task_name="ops.private-ipc-task",
        kwargs={"secret": "value"},
        require_api_enabled=False,
        tracking_mode="task",
    )

    assert result.status == "success"
    expected_process_group_kwargs = (
        {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
        if os.name == "nt"
        else {"start_new_session": True}
    )
    assert seen_paths == {
        "input": private_dir / "input.json",
        "task_log_id": private_dir / "task-log-id",
        "output": private_dir / "result.json",
        "process_group_kwargs": expected_process_group_kwargs,
    }
    assert not private_dir.exists()


@pytest.mark.asyncio
async def test_subprocess_runner_falls_back_when_loop_lacks_subprocess(
    monkeypatch,
    tmp_path,
):
    """Loops without subprocess support (Windows Selector) use the thread path."""

    @task
    def fallback_task(c):
        pass

    private_dir = tmp_path / "invoke-ipc"

    def fake_mkdtemp(*, prefix):
        private_dir.mkdir()
        return str(private_dir)

    async def fake_create_subprocess_exec(*args, **kwargs):
        raise NotImplementedError

    class FakeBlockingSubprocessRunner:
        def __init__(self, command, *, max_chars):
            self.command = command
            self.max_chars = max_chars

        def run(self):
            output_path = Path(self.command[self.command.index("--output") + 1])
            output_path.write_text(
                json.dumps(TaskExecutionResult(status="success").to_dict()),
                encoding="utf-8",
            )
            return subprocess.CompletedProcess(self.command, 0, b"", b"")

    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.tempfile.mkdtemp",
        fake_mkdtemp,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.asyncio.create_subprocess_exec",
        fake_create_subprocess_exec,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.BlockingSubprocessRunner",
        FakeBlockingSubprocessRunner,
    )

    result = await execute_task_in_subprocess(
        fallback_task,
        task_name="ops.fallback-task",
        kwargs={},
        require_api_enabled=False,
        tracking_mode="task",
    )

    assert result.status == "success"
    assert not private_dir.exists()


@pytest.mark.asyncio
async def test_subprocess_runner_marks_child_log_on_nonzero_exit(monkeypatch):
    @task(track=True)
    def scheduled_task(c):
        pass

    class FakeProcess:
        returncode = 137

        async def communicate(self):
            return b"", b"oom killed"

    class FakeTaskLogManager:
        def __init__(self, settings):
            pass

        def update_error(self, task_log_id, exception, message):
            calls.append((task_log_id, type(exception).__name__, message))

        def finalize(self, task_log_id):
            calls.append(("finalize", task_log_id))

    async def fake_create_subprocess_exec(*args, **kwargs):
        input_path = Path(args[args.index("--input") + 1])
        payload = json.loads(input_path.read_text(encoding="utf-8"))
        Path(payload["task_log_id_file"]).write_text("456", encoding="utf-8")
        return FakeProcess()

    calls = []

    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.asyncio.create_subprocess_exec",
        fake_create_subprocess_exec,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.TaskLogManager",
        FakeTaskLogManager,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.get_task_tracking_settings",
        lambda: {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,
        },
    )

    with pytest.raises(RuntimeError, match="exit=137"):
        await execute_task_in_subprocess(
            scheduled_task,
            task_name="ops.scheduled-task",
            kwargs={},
            require_api_enabled=False,
            tracking_mode="task",
        )

    assert calls == [
        (
            456,
            "InvokeSubprocessError",
            "Invoke subprocess failed (exit=137, stdout='', stderr='oom killed')",
        ),
        ("finalize", 456),
    ]


@pytest.mark.asyncio
async def test_thread_subprocess_runner_marks_log_on_cancel(monkeypatch, tmp_path):
    class FakeBlockingSubprocessRunner:
        instances = []

        def __init__(self, command, *, max_chars):
            self.command = command
            self.max_chars = max_chars
            self.returncode = None
            self.started = threading.Event()
            self.release = threading.Event()
            FakeBlockingSubprocessRunner.instances.append(self)

        def run(self):
            self.started.set()
            self.release.wait(timeout=5)
            self.returncode = -signal.SIGTERM
            return subprocess.CompletedProcess(self.command, self.returncode, b"", b"")

        def request_cancellation(self):
            calls.append(("request_cancellation", self.command))
            self.release.set()

        def kill(self):
            calls.append(("kill", self.command))
            self.release.set()

    class FakeTaskLogManager:
        def __init__(self, settings):
            pass

        def update_error(self, task_log_id, exception, message):
            calls.append((task_log_id, type(exception).__name__, message))

        def record_cancellation(self, task_log_id, *, timed_out):
            calls.append(("cancellation", task_log_id, timed_out))

        def record_cancel_delivery_lag(self, task_log_id, exception, timeout_seconds):
            calls.append(
                (
                    "lag",
                    task_log_id,
                    type(exception).__name__,
                    timeout_seconds,
                )
            )

        def finalize(self, task_log_id):
            calls.append(("finalize", task_log_id))

    calls = []

    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.BlockingSubprocessRunner",
        FakeBlockingSubprocessRunner,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.TaskLogManager",
        FakeTaskLogManager,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.get_task_tracking_settings",
        lambda: {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,
        },
    )

    run_task = asyncio.create_task(
        _run_via_thread_subprocess(
            [sys.executable, "-c", "pass"],
            output_path=tmp_path / "result.json",
            task_log_id=123,
            task_log_id_path=tmp_path / "task-log-id",
            timeout_seconds=30,
        )
    )

    while not FakeBlockingSubprocessRunner.instances:
        await asyncio.sleep(0)
    await asyncio.to_thread(FakeBlockingSubprocessRunner.instances[0].started.wait, 1)

    run_task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await run_task

    assert calls == [
        ("request_cancellation", [sys.executable, "-c", "pass"]),
        (123, "CancelledError", "Arq invoke job was cancelled"),
        ("cancellation", 123, False),
        ("lag", 123, "CancelledError", 30),
        ("finalize", 123),
    ]


@pytest.mark.asyncio
async def test_subprocess_runner_terminates_group_and_marks_child_log(
    monkeypatch,
):
    @task(track=True)
    def scheduled_task(c):
        pass

    class FakeProcess:
        pid = 4321
        returncode = None

        async def communicate(self):
            raise asyncio.CancelledError()

        async def wait(self):
            self.returncode = -signal.SIGTERM

    class FakeTaskLogManager:
        def __init__(self, settings):
            pass

        def update_error(self, task_log_id, exception, message):
            calls.append((task_log_id, type(exception).__name__, message))

        def record_cancellation(self, task_log_id, *, timed_out):
            calls.append(("cancellation", task_log_id, timed_out))

        def finalize(self, task_log_id):
            calls.append(("finalize", task_log_id))

    async def fake_create_subprocess_exec(*args, **kwargs):
        input_path = Path(args[args.index("--input") + 1])
        payload = json.loads(input_path.read_text(encoding="utf-8"))
        Path(payload["task_log_id_file"]).write_text("456", encoding="utf-8")
        process_kwargs.append(kwargs)
        return FakeProcess()

    calls = []
    signalled = []
    process_kwargs = []

    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.asyncio.create_subprocess_exec",
        fake_create_subprocess_exec,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.TaskLogManager",
        FakeTaskLogManager,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.get_task_tracking_settings",
        lambda: {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,
        },
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.is_windows", lambda: False
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.send_process_group_signal",
        lambda process, sig: signalled.append((process.pid, sig)),
    )

    with pytest.raises(asyncio.CancelledError):
        await execute_task_in_subprocess(
            scheduled_task,
            task_name="ops.scheduled-task",
            kwargs={},
            require_api_enabled=False,
            tracking_mode="task",
        )

    assert process_kwargs[0]["start_new_session"] is True
    assert signalled == [(4321, signal.SIGTERM)]
    assert calls == [
        (456, "CancelledError", "Arq invoke job was cancelled"),
        ("cancellation", 456, False),
        ("finalize", 456),
    ]


@pytest.mark.asyncio
async def test_async_subprocess_drains_large_streams_with_bounded_failure_message(
    tmp_path,
):
    command = [
        sys.executable,
        "-c",
        (
            "import sys; "
            "sys.stdout.write('o' * 1000000); "
            "sys.stderr.write('e' * 1000000); "
            "raise SystemExit(7)"
        ),
    ]

    with pytest.raises(InvokeSubprocessError) as exc_info:
        await _run_via_async_subprocess(
            command,
            output_path=tmp_path / "result.json",
            task_log_id=None,
            task_log_id_path=tmp_path / "task-log-id",
            timeout_seconds=10,
            max_message_chars=128,
        )

    message = str(exc_info.value)
    assert len(message) < 400
    assert "...[message truncated]..." in message
    assert "exit=7" in message


@pytest.mark.asyncio
async def test_thread_subprocess_drains_large_streams_with_bounded_failure_message(
    tmp_path,
):
    command = [
        sys.executable,
        "-c",
        (
            "import sys; "
            "sys.stdout.write('o' * 1000000); "
            "sys.stderr.write('e' * 1000000); "
            "raise SystemExit(7)"
        ),
    ]

    with pytest.raises(InvokeSubprocessError) as exc_info:
        await _run_via_thread_subprocess(
            command,
            output_path=tmp_path / "result.json",
            task_log_id=None,
            task_log_id_path=tmp_path / "task-log-id",
            timeout_seconds=10,
            max_message_chars=128,
        )

    message = str(exc_info.value)
    assert len(message) < 400
    assert "...[message truncated]..." in message
    assert "exit=7" in message


@pytest.mark.asyncio
async def test_async_subprocess_timeout_waits_for_process_and_readers(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.CANCELLATION_GRACE_PERIOD_SECONDS",
        0.2,
    )
    started_at = time.monotonic()

    with pytest.raises(asyncio.TimeoutError):
        await _run_via_async_subprocess(
            [
                sys.executable,
                "-c",
                "import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', \"import signal, time; signal.signal(getattr(signal, 'SIGBREAK', signal.SIGTERM), signal.SIG_IGN); time.sleep(60)\"]); time.sleep(60)",
            ],
            output_path=tmp_path / "result.json",
            task_log_id=None,
            task_log_id_path=tmp_path / "task-log-id",
            timeout_seconds=0.5,
            max_message_chars=128,
        )

    assert time.monotonic() - started_at < 10


@pytest.mark.asyncio
async def test_async_subprocess_re_cancellation_closes_process_identity(
    monkeypatch,
    tmp_path,
):
    class FakeProcess:
        pid = 4321
        returncode = None

        async def communicate(self):
            raise asyncio.CancelledError()

        async def wait(self):
            self.returncode = 0
            raise asyncio.CancelledError()

    process_identity = ProcessIdentity(
        pid=4321,
        create_time=100.0,
        process=SimpleNamespace(),
        windows_handle=123,
    )
    closed_identities = []
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.asyncio.create_subprocess_exec",
        lambda *args, **kwargs: asyncio.sleep(0, result=FakeProcess()),
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.capture_process_identity",
        lambda process: process_identity,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.close_process_identity",
        closed_identities.append,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.is_windows",
        lambda: False,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.send_process_group_signal",
        lambda process, sig: None,
    )

    with pytest.raises(asyncio.CancelledError):
        await _run_via_async_subprocess(
            [sys.executable, "-c", "pass"],
            output_path=tmp_path / "result.json",
            task_log_id=None,
            task_log_id_path=tmp_path / "task-log-id",
            timeout_seconds=None,
        )

    assert closed_identities == [process_identity]


def test_windows_process_tree_kill_falls_back_when_identity_capture_failed(
    monkeypatch,
):
    process = SimpleNamespace(pid=4321, returncode=0)
    child_kills = []
    kill_time_identity = ProcessIdentity(
        pid=4321,
        create_time=100.0,
        process=SimpleNamespace(
            children=lambda recursive: [
                SimpleNamespace(kill=lambda: child_kills.append(9876))
            ]
        ),
    )
    taskkill_calls = []
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.is_windows",
        lambda: True,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.capture_process_identity",
        lambda process: kill_time_identity,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.subprocess.run",
        lambda *args, **kwargs: taskkill_calls.append((args, kwargs)),
    )

    kill_process_group(process, None)

    assert len(taskkill_calls) == 1
    assert child_kills == [9876]


def test_windows_process_tree_kill_skips_reused_pid(monkeypatch):
    class ReusedProcess:
        def create_time(self):
            return 200.0

    process = SimpleNamespace(pid=4321, returncode=0)
    process_identity = ProcessIdentity(
        pid=4321,
        create_time=100.0,
        process=SimpleNamespace(),
    )
    taskkill_calls = []
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.psutil",
        psutil_stub(lambda pid: ReusedProcess()),
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.subprocess.run",
        lambda *args, **kwargs: taskkill_calls.append((args, kwargs)),
    )

    kill_windows_process_tree(process, process_identity)

    assert taskkill_calls == []


def test_windows_process_tree_kill_fails_closed_for_access_denied(monkeypatch):
    class InaccessibleProcess:
        def create_time(self):
            raise psutil.AccessDenied(4321)

    process = SimpleNamespace(pid=4321, returncode=0)
    process_identity = ProcessIdentity(
        pid=4321,
        create_time=100.0,
        process=SimpleNamespace(),
    )
    taskkill_calls = []
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.psutil",
        psutil_stub(lambda pid: InaccessibleProcess()),
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.subprocess.run",
        lambda *args, **kwargs: taskkill_calls.append((args, kwargs)),
    )

    kill_windows_process_tree(process, process_identity)

    assert taskkill_calls == []


def test_posix_process_group_kill_continues_when_recorded_pid_is_gone(monkeypatch):
    process = SimpleNamespace(pid=4321, returncode=0)
    sigkill = 9
    process_identity = ProcessIdentity(
        pid=4321,
        create_time=100.0,
        process=SimpleNamespace(),
    )
    signals = []
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.is_windows",
        lambda: False,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.signal.SIGKILL",
        sigkill,
        raising=False,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.psutil",
        psutil_stub(lambda pid: (_ for _ in ()).throw(psutil.NoSuchProcess(pid))),
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.send_process_group_signal",
        lambda target, sig: signals.append((target.pid, sig)),
    )

    kill_process_group(process, process_identity)

    assert signals == [(4321, sigkill)]


def test_posix_process_group_kill_skips_creation_time_mismatch(monkeypatch):
    class ReusedProcess:
        def create_time(self):
            return 200.0

    process = SimpleNamespace(pid=4321, returncode=0)
    process_identity = ProcessIdentity(
        pid=4321,
        create_time=100.0,
        process=SimpleNamespace(),
    )
    signals = []
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.is_windows",
        lambda: False,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.psutil",
        psutil_stub(lambda pid: ReusedProcess()),
    )
    monkeypatch.setattr(
        "fast_domain.invoke.subprocess_runner.send_process_group_signal",
        lambda target, sig: signals.append((target.pid, sig)),
    )

    kill_process_group(process, process_identity)

    assert signals == []


@pytest.mark.skipif(os.name != "nt", reason="Windows-specific process handling")
@pytest.mark.asyncio
async def test_windows_process_group_termination_kills_sleeping_child():
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        "import time; time.sleep(60)",
        **get_subprocess_process_group_kwargs(),
    )

    try:
        terminate_process_group(process)
        await asyncio.wait_for(process.wait(), timeout=5)
        assert process.returncode is not None
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
