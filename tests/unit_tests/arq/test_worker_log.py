import io
import logging
import re
import time

import fakeredis.aioredis
import pytest
from arq.connections import ArqRedis
from arq.constants import abort_jobs_ss, retry_key_prefix
from arq.logs import default_log_config
from arq.worker import Function, Retry, Worker

from fast_domain.arq import (
    InvokeJobRef,
    InvokeJobRefResolver,
    WorkerLogEvent,
    WorkerTaskCounts,
    parse_worker_log_line,
    summarize_worker_lifecycle,
)
from fast_domain.arq.invoke_bridge import (
    get_invoke_cron_job_name,
    register_invoke_task_crons,
    register_invoke_task_jobs,
    register_invoke_task_random,
)
from fast_domain.arq.worker_builder import build_registry
from fast_domain.arq.worker_registry import WorkerRegistry
from fast_domain.invoke import task
from fast_domain.invoke.duplicate_guard import TaskResourceBusyError
from fast_domain.invoke.subprocess_runner import InvokeSubprocessError


@pytest.mark.asyncio
async def test_arq_028_worker_lifecycle_golden_lines(monkeypatch):
    """Capture golden lines from arq 0.28 Worker burst mode with fakeredis.

    fakeredis does not implement the INFO command arq runs during worker
    startup, so the test skips only that informational probe. The worker loop,
    queue operations, lifecycle logging, and default arq formatter are real.
    """

    server = fakeredis.aioredis.FakeServer()
    log_stream = io.StringIO()
    arq_logger = logging.getLogger("arq")
    log_config = default_log_config(False)
    formatter_config = log_config["formatters"]["arq.standard"]
    formatter = logging.Formatter(
        fmt=formatter_config["format"],
        datefmt=formatter_config["datefmt"],
    )
    handler = logging.StreamHandler(log_stream)
    handler.setFormatter(formatter)
    previous_level = arq_logger.level
    previous_propagate = arq_logger.propagate
    arq_logger.setLevel(logging.INFO)
    arq_logger.propagate = False
    arq_logger.addHandler(handler)

    async def skip_unsupported_info(*args, **kwargs):
        return None

    monkeypatch.setattr("arq.worker.log_redis_info", skip_unsupported_info)

    async def succeeds(ctx):
        return "ok"

    async def fails(ctx):
        raise ValueError("boom")

    async def retries(ctx):
        raise Retry(defer=0.1)

    async def should_not_run(ctx):
        raise AssertionError("an aborted job must not run")

    async def run_case(
        *,
        job_id,
        function_name,
        coroutine,
        max_tries=None,
        retry_count=0,
        abort=False,
    ):
        fake_redis = fakeredis.aioredis.FakeRedis(server=server)
        redis_pool = ArqRedis(fake_redis.connection_pool)
        await redis_pool.enqueue_job(function_name, _job_id=job_id)
        if retry_count:
            await redis_pool.set(f"{retry_key_prefix}{job_id}", retry_count)
        if abort:
            await redis_pool.zadd(abort_jobs_ss, {job_id: 1})

        worker = Worker(
            functions=[Function(function_name, coroutine, None, None, None, max_tries)],
            redis_pool=redis_pool,
            burst=True,
            max_burst_jobs=1,
            poll_delay=0.001,
            health_check_interval=3600,
            allow_abort_jobs=abort,
        )
        await worker.main()
        await worker.close()

    try:
        await run_case(
            job_id="job-success",
            function_name="invoke_task:ops.success-task",
            coroutine=succeeds,
        )
        await run_case(
            job_id="job-failure",
            function_name="invoke_task:ops.failure-task",
            coroutine=fails,
        )
        await run_case(
            job_id="job-retry",
            function_name="invoke_random_task:ops.retry-task",
            coroutine=retries,
        )
        await run_case(
            job_id="job-max-retries",
            function_name="invoke_task:ops.max-retries-task",
            coroutine=succeeds,
            max_tries=1,
            retry_count=1,
        )
        await run_case(
            job_id="job-abort",
            function_name="invoke_task:ops.aborted-task",
            coroutine=should_not_run,
            abort=True,
        )
    finally:
        arq_logger.removeHandler(handler)
        handler.close()
        arq_logger.setLevel(previous_level)
        arq_logger.propagate = previous_propagate

    lifecycle_lines = [
        line
        for line in log_stream.getvalue().splitlines()
        if re.match(r"\d{2}:\d{2}:\d{2}:\s+\d", line)
    ]
    events = [parse_worker_log_line(line) for line in lifecycle_lines]
    events = [event for event in events if event is not None]

    assert [
        (event.lifecycle, event.job_ref, event.exception_type, event.max_retries_exceeded)
        for event in events
    ] == [
        ("start", "job-success:invoke_task:ops.success-task", None, False),
        ("completion", "job-success:invoke_task:ops.success-task", None, False),
        ("start", "job-failure:invoke_task:ops.failure-task", None, False),
        ("failure", "job-failure:invoke_task:ops.failure-task", "ValueError", False),
        ("start", "job-retry:invoke_random_task:ops.retry-task", None, False),
        ("retry", "job-retry:invoke_random_task:ops.retry-task", None, False),
        ("failure", "job-max-retries:invoke_task:ops.max-retries-task", None, True),
        ("abort", "job-abort:invoke_task:ops.aborted-task", None, False),
    ]


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (
            "10:30:00:   0.01s → busy:invoke_task:ops.busy-task()",
            WorkerLogEvent("start", "busy:invoke_task:ops.busy-task", None, False),
        ),
        (
            "10:30:00:   0.02s ← job-1:invoke_task:ops.task ● 'done'",
            WorkerLogEvent("completion", "job-1:invoke_task:ops.task", None, False),
        ),
        (
            "10:30:00:   0.01s ! failed:invoke_task:ops.failed-task failed, ValueError: invalid value",
            WorkerLogEvent(
                "failure", "failed:invoke_task:ops.failed-task", "ValueError", False
            ),
        ),
        (
            "10:30:00:   0.01s ! retries:invoke_task:ops.failed-task max retries 3 exceeded",
            WorkerLogEvent("failure", "retries:invoke_task:ops.failed-task", None, True),
        ),
        (
            "10:30:00:   0.01s ↻ retry:invoke_task:ops.failed-task retrying job in 1.00s",
            WorkerLogEvent("retry", "retry:invoke_task:ops.failed-task", None, False),
        ),
    ],
)
def test_parse_worker_log_line_preserves_golden_events(line, expected):
    assert parse_worker_log_line(line) == expected


@pytest.mark.parametrize(
    "line",
    [
        "10:30:00:   0.01s → " + "x" + "(" * 20000,
        "10:30:00:   0.01s ! " + " failed, " * 5000 + "ValueError: x",
        "10:30:00:   0.01s ! job-1" + " failed, " * 5000 + "ValueError",
    ],
    ids=("start-open-parens", "failure-plan-input", "failure-repeated-without-colon"),
)
def test_parse_worker_log_line_handles_adversarial_bodies_quickly(line):
    started = time.perf_counter()

    event = parse_worker_log_line(line)

    elapsed = time.perf_counter() - started
    assert event is None
    assert elapsed < 1


def test_parse_worker_log_line_accepts_nested_parentheses_in_start_kwargs():
    line = (
        "10:30:00:   0.01s → "
        "job-1:invoke_task:ops.task(kwargs={'a': (1, 2)}) try=2"
    )

    assert parse_worker_log_line(line) == WorkerLogEvent(
        "start", "job-1:invoke_task:ops.task", None, False
    )


def test_parse_worker_log_line_skips_journald_prefix():
    line = "2026-10-16T10:30:00Z worker[123]: 10:30:00:   0.02s ← job-1:invoke_task:ops.task ● 'done'"

    assert parse_worker_log_line(line) == WorkerLogEvent(
        lifecycle="completion",
        job_ref="job-1:invoke_task:ops.task",
        exception_type=None,
        max_retries_exceeded=False,
    )


def test_parse_worker_log_line_handles_retry_and_abort_variants():
    assert parse_worker_log_line(
        "10:30:00:   0.02s ↻ job-1:invoke_task:ops.task cancelled, will be run again"
    ) == WorkerLogEvent("retry", "job-1:invoke_task:ops.task", None, False)
    assert parse_worker_log_line(
        "10:30:00:   0.02s ⊘ job-1:invoke_task:ops.task aborted"
    ) == WorkerLogEvent("abort", "job-1:invoke_task:ops.task", None, False)
    assert parse_worker_log_line("10:30:00: task finished") is None


@pytest.mark.parametrize(
    ("line", "lifecycle"),
    [
        ("10:30:00:   0.01s → job-1:invoke_task:ops.task()\r\n", "start"),
        ("10:30:00:   0.01s ← job-1:invoke_task:ops.task ● 'ok'\r\n", "completion"),
        # A None result logs "● " with nothing after; log shippers often strip it.
        ("10:30:00:   0.01s ← job-1:invoke_task:ops.task ●", "completion"),
        ("10:30:00:   0.01s ← job-1:invoke_task:ops.task ● ", "completion"),
        (
            "[12:00:00:000] app: 10:30:00:   0.01s → job-1:invoke_task:ops.task()",
            "start",
        ),
    ],
)
def test_parse_worker_log_line_tolerates_line_endings_and_prefix_clocks(
    line, lifecycle
):
    assert parse_worker_log_line(line) == WorkerLogEvent(
        lifecycle, "job-1:invoke_task:ops.task", None, False
    )


def test_invoke_job_ref_resolver_resolves_registered_job_kinds():
    @task(api_enabled=True)
    def api_task(c):
        pass

    @task(arq_cron={"name": "custom-cron-name", "minute": 0})
    def cron_task(c):
        pass

    @task(arq_random={"runs": 1, "window": "1d"})
    def random_task(c):
        pass

    @task(arq_random={"runs": 1, "window": "1d"})
    def planner_task(c):
        pass

    resolver = InvokeJobRefResolver.from_tasks(
        [
            ("ops.api-task", api_task),
            ("ops.cron-task", cron_task),
            ("ops.random-task", random_task),
            ("ops.planner-task", planner_task),
        ]
    )

    assert resolver.resolve("job-1:invoke_task:ops.api-task") == InvokeJobRef(
        "api", "ops.api-task"
    )
    assert resolver.resolve(
        "ops.random-task:20261016T000000Z:2:invoke_random_task:ops.random-task"
    ) == InvokeJobRef("random", "ops.random-task")
    assert resolver.resolve("invoke_random_planner:ops.planner-task") == InvokeJobRef(
        "random_planner", "ops.planner-task"
    )
    assert resolver.resolve("custom-cron-name") == InvokeJobRef(
        "cron", "ops.cron-task"
    )
    assert resolver.resolve("job-2:invoke_task:ops.unknown-task") is None
    assert resolver.resolve("job-3:ordinary_arq_job") is None


def test_invoke_job_ref_resolver_from_registry_resolves_invoke_and_native_defs():
    @task(api_enabled=True)
    def api_task(c):
        pass

    @task(arq_cron={"name": "custom-cron-name", "minute": 0})
    def cron_task(c):
        pass

    @task(arq_random={"runs": 1, "window": "1d"})
    def random_task(c):
        pass

    @task(arq_random={"runs": 1, "window": "1d"})
    def planner_task(c):
        pass

    async def native_overlap_job(ctx):
        pass

    async def native_job(ctx):
        pass

    async def native_cron(ctx):
        pass

    registry = WorkerRegistry()
    registry.job(native_overlap_job, name="ops.api-task")
    registry.job(native_job, name="ordinary_arq_job")
    registry.cron(native_cron, name="native-cron")
    register_invoke_task_jobs(registry, tasks=[("ops.api-task", api_task)])
    register_invoke_task_crons(registry, tasks=[("ops.cron-task", cron_task)])
    register_invoke_task_random(
        registry,
        tasks=[("ops.random-task", random_task), ("ops.planner-task", planner_task)],
    )

    resolver = InvokeJobRefResolver.from_registry(registry)

    assert resolver.resolve("job-1:invoke_task:ops.api-task") == InvokeJobRef(
        "api", "ops.api-task"
    )
    assert resolver.resolve(
        "ops.random-task:20261016T000000Z:2:invoke_random_task:ops.random-task"
    ) == InvokeJobRef("random", "ops.random-task")
    assert resolver.resolve("invoke_random_planner:ops.planner-task") == InvokeJobRef(
        "random_planner", "ops.planner-task"
    )
    assert resolver.resolve("custom-cron-name") == InvokeJobRef(
        "cron", "ops.cron-task"
    )
    assert resolver.resolve("ordinary-job-1:ordinary_arq_job") == InvokeJobRef(
        "native", "ordinary_arq_job"
    )
    assert resolver.resolve("native-cron") == InvokeJobRef(
        "native_cron", "native-cron"
    )
    assert resolver.resolve("job-id:native-cron") is None


def test_invoke_job_ref_resolver_from_registry_resolves_stale_task_cron(monkeypatch):
    from fast_domain.config import config

    monkeypatch.setattr(config.tasks, "enable_stale_task_reconciliation", True)
    registry = build_registry(module_names=[], task_package_names=[])

    resolver = InvokeJobRefResolver.from_registry(registry)

    assert resolver.resolve("tasks.reconcile-stale-task-logs") == InvokeJobRef(
        "cron", "tasks.reconcile-stale-task-logs"
    )


def test_invoke_job_ref_resolver_from_registry_resolves_asset_job():
    registry = build_registry(
        module_names=["fast_domain.assets.arq.arq_defs"],
        task_package_names=[],
    )

    resolver = InvokeJobRefResolver.from_registry(registry)

    assert resolver.resolve("asset-job-1:verify_asset_job") == InvokeJobRef(
        "native", "verify_asset_job"
    )


def test_invoke_job_ref_resolver_from_registry_bounds_the_colon_walk():
    registry = build_registry(
        module_names=["fast_domain.assets.arq.arq_defs"],
        task_package_names=[],
    )
    resolver = InvokeJobRefResolver.from_registry(registry)
    expected = InvokeJobRef("native", "verify_asset_job")
    adversarial = ":" * 200_000

    started = time.perf_counter()
    unresolved = resolver.resolve(adversarial)
    resolved = resolver.resolve(adversarial + "asset-job-1:verify_asset_job")
    elapsed = time.perf_counter() - started

    assert unresolved is None
    assert resolved == expected
    assert elapsed < 1


def test_invoke_job_ref_resolver_from_registry_accepts_longest_name_at_the_bound():
    async def long_named_job(ctx):
        pass

    registry = WorkerRegistry()
    registry.job(long_named_job, name="ops:long-named-job")
    resolver = InvokeJobRefResolver.from_registry(registry)
    expected = InvokeJobRef("native", "ops:long-named-job")

    assert resolver.resolve(":ops:long-named-job") == expected
    assert resolver.resolve("job-1:ops:long-named-job") == expected
    assert resolver.resolve("job-1:ops:long-named-jobx") is None
    assert resolver.resolve("job-1:xops:long-named-job") is None


def test_invoke_job_ref_resolver_from_registry_without_jobs_resolves_nothing():
    resolver = InvokeJobRefResolver.from_registry(WorkerRegistry())

    assert resolver.resolve("job-1:ordinary_arq_job") is None
    assert resolver.resolve(":") is None


def test_summarize_worker_lifecycle_classifies_skips_and_subprocess_failures():
    @task(api_enabled=True)
    def busy_task(c):
        pass

    @task(api_enabled=True)
    def subprocess_task(c):
        pass

    @task(api_enabled=True)
    def failed_task(c):
        pass

    @task(arq_random={"runs": 1, "window": "1d"})
    def planner_task(c):
        pass

    resolver = InvokeJobRefResolver.from_tasks(
        [
            ("ops.busy-task", busy_task),
            ("ops.subprocess-task", subprocess_task),
            ("ops.failed-task", failed_task),
            ("ops.planner-task", planner_task),
        ]
    )
    lines = [
        "10:30:00:   0.01s → busy:invoke_task:ops.busy-task()",
        f"10:30:00:   0.01s ! busy:invoke_task:ops.busy-task failed, {TaskResourceBusyError.__name__}: resource is busy",
        f"10:30:00:   0.01s ! subprocess:invoke_task:ops.subprocess-task failed, {InvokeSubprocessError.__name__}: subprocess failed",
        "10:30:00:   0.01s ! failed:invoke_task:ops.failed-task failed, ValueError: invalid value",
        "10:30:00:   0.01s ! retries:invoke_task:ops.failed-task max retries 3 exceeded",
        "10:30:00:   0.01s ↻ retry:invoke_task:ops.failed-task retrying job in 1.00s",
        "10:30:00:   0.01s ⊘ abort:invoke_task:ops.failed-task aborted before start",
        "10:30:00:   0.01s → invoke_random_planner:ops.planner-task()",
        "10:30:00:   0.01s ← invoke_random_planner:ops.planner-task ● None",
    ]

    assert summarize_worker_lifecycle(lines, resolver) == [
        WorkerTaskCounts(
            task_name="ops.busy-task",
            starts=1,
            completions=0,
            failures=0,
            skipped=1,
            retries=0,
            aborts=0,
            invoke_subprocess_failed=False,
        ),
        WorkerTaskCounts(
            task_name="ops.failed-task",
            starts=0,
            completions=0,
            failures=2,
            skipped=0,
            retries=1,
            aborts=1,
            invoke_subprocess_failed=False,
        ),
        WorkerTaskCounts(
            task_name="ops.subprocess-task",
            starts=0,
            completions=0,
            failures=1,
            skipped=0,
            retries=0,
            aborts=0,
            invoke_subprocess_failed=True,
        ),
    ]


def test_summarize_worker_lifecycle_counts_native_failures():
    async def native_job(ctx):
        pass

    registry = WorkerRegistry()
    registry.job(native_job)
    resolver = InvokeJobRefResolver.from_registry(registry)
    lines = [
        "10:30:00:   0.01s ! job-1:native_job failed, ValueError: invalid value",
    ]

    assert summarize_worker_lifecycle(lines, resolver) == [
        WorkerTaskCounts(
            task_name="native_job",
            starts=0,
            completions=0,
            failures=1,
            skipped=0,
            retries=0,
            aborts=0,
            invoke_subprocess_failed=False,
            kind="native",
        )
    ]


def test_summarize_worker_lifecycle_separates_invoke_and_native_rows():
    async def native_job(ctx):
        pass

    async def invoke_job(ctx):
        pass

    registry = WorkerRegistry()
    registry.job(native_job, name="ops.shared-task")
    registry.job(
        invoke_job,
        name="invoke_task:ops.shared-task",
        invoke_task_name="ops.shared-task",
    )
    resolver = InvokeJobRefResolver.from_registry(registry)
    lines = [
        "10:30:00:   0.01s ! native-1:ops.shared-task failed, ValueError: native",
        "10:30:00:   0.01s ! invoke-1:invoke_task:ops.shared-task failed, ValueError: invoke",
    ]

    assert [
        (row.task_name, row.kind, row.failures)
        for row in summarize_worker_lifecycle(lines, resolver)
    ] == [
        ("ops.shared-task", "invoke", 1),
        ("ops.shared-task", "native", 1),
    ]


def test_register_invoke_task_crons_uses_shared_name_helper():
    @task(arq_cron={"name": "custom-cron-name", "minute": 0})
    def cron_task(c):
        pass

    registry = WorkerRegistry()

    register_invoke_task_crons(registry, tasks=[("ops.cron-task", cron_task)])

    assert get_invoke_cron_job_name(
        "ops.cron-task", cron_task.arq_cron
    ) == "custom-cron-name"
    assert [cron_job.name for cron_job in registry.cron_jobs] == ["custom-cron-name"]
