import asyncio
from datetime import datetime, timezone
from random import Random
from types import SimpleNamespace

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
from fast_domain.invoke.execution_parameters import normalize_scheduled_task_parameters
from fast_domain.invoke.invoke_runner import _resolve_task
from fast_domain.invoke.service import TaskExecutionResult
from fast_domain.invoke.subprocess_runner import get_task_ref
from tests.support.invoke import make_fake_task_log_manager, make_tracking_settings


@task
def module_fallback_task(c):
    pass


class FakeRedis:
    def __init__(self):
        self.calls = []

    async def enqueue_job(self, job_name, **kwargs):
        self.calls.append({"job_name": job_name, **kwargs})
        return SimpleNamespace(job_id=kwargs["_job_id"])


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
        pytest.param({}, {"hour": 3}, True, id="cron-without-job-timeout"),
        pytest.param(
            {"timeout": 900},
            {"hour": 3},
            False,
            id="job-timeout-used",
        ),
        pytest.param(
            {"timeout": 900},
            {"hour": 3, "timeout": 1200},
            False,
            id="cron-timeout-overrides-job",
        ),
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


async def test_register_invoke_task_random_passes_parameters_to_planner():
    @task(arq_random={"runs": 2, "window": "1d", "parameters": {"mode": "full"}})
    def random_task(c, mode="incremental"):
        pass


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


@pytest.mark.parametrize(
    (
        "runner_kind",
        "task_options",
        "call_kwargs",
        "expected_kwargs",
        "require_api_enabled",
        "tracking_mode",
        "task_log_id",
        "timeout_seconds",
        "task_log_option_json",
        "result_task_log_id",
    ),
    [
        pytest.param(
            "cron",
            {"track": True, "arq_cron": {"minute": 0}},
            {},
            {},
            False,
            "task",
            None,
            None,
            {"execution_origin": "arq_cron"},
            1,
            id="cron-task",
        ),
        pytest.param(
            "job",
            {"api_enabled": True, "arq_job": {"timeout": 900}},
            {},
            {},
            True,
            "api",
            123,
            900,
            None,
            123,
            id="arq-job-timeout",
        ),
        pytest.param(
            "cron_registry",
            {
                "track": True,
                "arq_cron": {"minute": 0, "parameters": {"retention_days": 30}},
            },
            {},
            {"retention_days": 30},
            False,
            "task",
            None,
            None,
            {"execution_origin": "arq_cron"},
            1,
            id="cron-parameters",
        ),
        pytest.param(
            "cron_registry",
            {
                "track": True,
                "arq_job": {"timeout": 900},
                "arq_cron": {"minute": 0, "timeout": 1200},
            },
            {},
            {},
            False,
            "task",
            None,
            1200,
            {"execution_origin": "arq_cron"},
            1,
            id="cron-timeout-override",
        ),
        pytest.param(
            "random",
            {"track": True, "arq_random": {"runs": 2, "window": "1d"}},
            {},
            {},
            False,
            "task",
            None,
            None,
            None,
            2,
            id="random-task",
        ),
        pytest.param(
            "random",
            {"track": True, "arq_random": {"runs": 2, "window": "1d"}},
            {"mode": "full"},
            {"mode": "full"},
            False,
            "task",
            None,
            None,
            None,
            2,
            id="random-task-kwargs",
        ),
    ],
)
async def test_invoke_runners_pass_expected_keyword_arguments(
    monkeypatch,
    runner_kind,
    task_options,
    call_kwargs,
    expected_kwargs,
    require_api_enabled,
    tracking_mode,
    task_log_id,
    timeout_seconds,
    task_log_option_json,
    result_task_log_id,
):
    @task(**task_options)
    def sample(c, retention_days=7, mode="incremental"):
        pass

    observed = {}

    async def fake_execute(task_obj, **kwargs):
        observed.update(task_obj=task_obj, **kwargs)
        return TaskExecutionResult(
            status="success",
            stdout="ok",
            task_log_id=result_task_log_id,
        )

    monkeypatch.setattr(
        "fast_domain.arq.invoke_bridge.execute_task_in_subprocess",
        fake_execute,
    )

    if runner_kind == "cron":
        runner = create_invoke_cron_task("ops.sample", sample)
        result = await runner({})
    elif runner_kind == "job":
        runner = create_invoke_job_task("ops.sample", sample)
        result = await runner({}, task_log_id=task_log_id)
    elif runner_kind == "cron_registry":
        registry = WorkerRegistry()
        register_invoke_task_crons(registry, tasks=[("ops.sample", sample)])
        result = await registry.cron_jobs[0].func({})
    else:
        runner = create_invoke_random_task("ops.sample", sample)
        result = await runner({}, kwargs=call_kwargs)

    expected = {
        "task_name": "ops.sample",
        "kwargs": expected_kwargs,
        "require_api_enabled": require_api_enabled,
        "tracking_mode": tracking_mode,
    }
    if task_log_id is not None:
        expected["task_log_id"] = task_log_id
    if timeout_seconds is not None:
        expected["timeout_seconds"] = timeout_seconds
    if task_log_option_json is not None:
        expected["task_log_option_json"] = task_log_option_json

    assert observed.pop("task_obj") is sample
    assert observed == expected
    assert result["status"] == "success"
    assert result["stdout"] == "ok"
    assert result["task_log_id"] == result_task_log_id


async def test_create_invoke_random_planner_enqueues_deferred_jobs():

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


async def test_create_invoke_random_planner_enqueues_configured_parameters():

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


async def test_create_invoke_job_task_marks_task_log_error_on_cancel(monkeypatch):
    @task(api_enabled=True)
    def api_task(c):
        pass

    async def fake_execute(*args, **kwargs):
        raise asyncio.CancelledError()


    FakeTaskLogManager, calls = make_fake_task_log_manager()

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
        lambda: make_tracking_settings(),
    )

    runner = create_invoke_job_task("ops.api-task", api_task)

    with pytest.raises(asyncio.CancelledError):
        await runner({}, task_log_id=123)

    assert calls == [
        (123, "CancelledError", "Arq invoke job was cancelled"),
        ("cancellation", 123, False),
        ("finalize", 123),
    ]


@pytest.mark.parametrize(
    ("kwargs", "expected_message"),
    [
        pytest.param(
            {"unknown": "sensitive-value"},
            (
                "Unknown task execution parameter(s): unknown. "
                "Allowed parameter(s): count."
            ),
            id="unknown-parameter",
        ),
        pytest.param(
            {"count": "sensitive-value"},
            "Invalid task execution parameter value(s): count must be int, got str.",
            id="invalid-type",
        ),
        pytest.param(
            ["count"],
            "Task execution parameters must be a JSON object.",
            id="non-object-parameters",
        ),
    ],
)
async def test_create_invoke_job_task_rejects_invalid_parameters_without_running_task(
    monkeypatch, kwargs, expected_message
):
    @task(api_enabled=True)
    def api_task(c, count: int = 1):
        pass

    execution_calls = []
    task_logs = {}

    class FakeTaskLogManager:
        def __init__(self, settings):
            pass

        def update_error(self, task_log_id, exception, message):
            task_logs[task_log_id] = {
                "error_type": type(exception).__name__,
                "message": message,
            }

        def finalize(self, task_log_id):
            task_logs[task_log_id]["status"] = "error"

    async def fake_execute(task_obj, **subprocess_kwargs):
        execution_calls.append((task_obj, subprocess_kwargs))
        return TaskExecutionResult(status="success", task_log_id=123)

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
        lambda: make_tracking_settings(),
    )

    runner = create_invoke_job_task("ops.api-task", api_task)

    result = await runner({}, task_log_id=123, kwargs=kwargs)

    assert execution_calls == []
    assert result["status"] == "error"
    assert result["error_type"] == "InvalidTaskExecutionParametersError"
    assert result["error_message"] == expected_message
    assert "sensitive-value" not in result["error_message"]
    assert task_logs == {
        123: {
            "error_type": "InvalidTaskExecutionParametersError",
            "message": expected_message,
            "status": "error",
        }
    }


async def test_create_invoke_job_task_forwards_valid_parameters_unchanged(monkeypatch):
    @task(api_enabled=True)
    def api_task(c, count: int = 1, mode: str = "incremental"):
        pass

    kwargs = {"count": 3, "mode": "full"}
    observed = {}

    async def fake_execute(task_obj, **subprocess_kwargs):
        observed.update(task_obj=task_obj, **subprocess_kwargs)
        return TaskExecutionResult(status="success", task_log_id=123)

    monkeypatch.setattr(
        "fast_domain.arq.invoke_bridge.execute_task_in_subprocess",
        fake_execute,
    )

    runner = create_invoke_job_task("ops.api-task", api_task)

    result = await runner({}, task_log_id=123, kwargs=kwargs)

    assert observed["task_obj"] is api_task
    assert observed["kwargs"] == kwargs
    assert kwargs == {"count": 3, "mode": "full"}
    assert result["status"] == "success"


@pytest.mark.parametrize(
    ("kwargs", "expected_message"),
    [
        pytest.param(
            {"unknown": "sensitive-value"},
            (
                "Unknown task execution parameter(s): unknown. "
                "Allowed parameter(s): count."
            ),
            id="unknown-parameter",
        ),
        pytest.param(
            {"count": "sensitive-value"},
            "Invalid task execution parameter value(s): count must be int, got str.",
            id="invalid-type",
        ),
    ],
)
async def test_create_invoke_random_task_rejects_invalid_parameters_without_running_task(
    monkeypatch, caplog, kwargs, expected_message
):
    @task(arq_random={"runs": 1, "window": "1d"})
    def random_task(c, count: int = 1):
        pass

    execution_calls = []

    async def fake_execute(task_obj, **subprocess_kwargs):
        execution_calls.append((task_obj, subprocess_kwargs))
        return TaskExecutionResult(status="success")

    monkeypatch.setattr(
        "fast_domain.arq.invoke_bridge.execute_task_in_subprocess",
        fake_execute,
    )

    runner = create_invoke_random_task("ops.random-task", random_task)

    with caplog.at_level("WARNING", logger="fast_domain.arq.invoke_bridge"):
        result = await runner({}, kwargs=kwargs)

    assert execution_calls == []
    assert result["status"] == "error"
    assert result["error_type"] == "InvalidTaskExecutionParametersError"
    assert result["error_message"] == expected_message
    assert "sensitive-value" not in result["error_message"]
    assert "ops.random-task" in caplog.text
    assert expected_message in caplog.text


async def test_create_invoke_random_task_forwards_scheduled_parameters_unchanged(
    monkeypatch,
):
    arq_random = {
        "runs": 1,
        "window": "1d",
        "parameters": {"count": 3, "mode": "full"},
    }

    @task(arq_random=arq_random)
    def random_task(c, count: int = 1, mode: str = "incremental"):
        pass

    kwargs = normalize_scheduled_task_parameters(
        random_task,
        arq_random,
        "arq_random",
    )
    observed = {}

    async def fake_execute(task_obj, **subprocess_kwargs):
        observed.update(task_obj=task_obj, **subprocess_kwargs)
        return TaskExecutionResult(status="success")

    monkeypatch.setattr(
        "fast_domain.arq.invoke_bridge.execute_task_in_subprocess",
        fake_execute,
    )

    runner = create_invoke_random_task("ops.random-task", random_task)

    result = await runner({}, kwargs=kwargs)

    assert observed["task_obj"] is random_task
    assert observed["kwargs"] == kwargs == {"count": 3, "mode": "full"}
    assert result["status"] == "success"
