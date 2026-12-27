from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from random import Random
from typing import Any, Iterable

from basekit.discovery import DiscoveryFailure
from invoke import Task

from fast_domain.config import config
from fast_domain.discovery import raise_discovery_failures
from fast_domain.invoke.execution_parameters import (
    InvalidTaskExecutionParametersError,
    normalize_scheduled_task_parameters,
    normalize_task_execution_parameters,
)
from fast_domain.invoke.loader import list_tasks_from_packages
from fast_domain.invoke.schedule import (
    floor_utc_window_start,
    format_window_key,
    generate_random_offsets,
    get_window_start_cron,
    parse_window_seconds,
)
from fast_domain.invoke.service import TaskExecutionResult
from fast_domain.invoke.subprocess_runner import (
    execute_task_in_subprocess,
    mark_task_log_cancelled,
    mark_task_log_failed,
)

logger = logging.getLogger(__name__)


def _sanitize_task_name(task_name: str) -> str:
    return task_name.replace(".", "_").replace("-", "_")


def _create_invoke_subprocess_runner(
    task_name: str,
    task_obj: Task,
    *,
    name_prefix: str,
    require_api_enabled: bool,
    tracking_mode: str,
    fixed_kwargs: dict | None = None,
    accepts_kwargs: bool = False,
    requires_task_log_id: bool = False,
    mark_cancelled: bool = False,
    timeout_seconds: Any = None,
    task_log_option_json: dict[str, Any] | None = None,
):
    async def run_subprocess(
        *,
        kwargs: dict | None = None,
        task_log_id: int | None = None,
    ):
        if accepts_kwargs:
            try:
                subprocess_input_kwargs = normalize_task_execution_parameters(
                    task_obj,
                    kwargs,
                )
            except InvalidTaskExecutionParametersError as exc:
                if task_log_id is not None:
                    mark_task_log_failed(task_log_id, exc)
                else:
                    logger.warning(
                        "Rejected invalid parameters for invoke task %s: %s",
                        task_name,
                        exc,
                    )
                return TaskExecutionResult(
                    status="error",
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                    task_log_id=task_log_id,
                ).to_dict()
        else:
            subprocess_input_kwargs = dict(kwargs or {})

        subprocess_kwargs = {
            "task_name": task_name,
            "kwargs": subprocess_input_kwargs,
            "require_api_enabled": require_api_enabled,
            "tracking_mode": tracking_mode,
        }
        if task_log_id is not None:
            subprocess_kwargs["task_log_id"] = task_log_id
        if timeout_seconds is not None:
            subprocess_kwargs["timeout_seconds"] = timeout_seconds
        if task_log_option_json is not None:
            subprocess_kwargs["task_log_option_json"] = task_log_option_json

        try:
            result = await execute_task_in_subprocess(task_obj, **subprocess_kwargs)
            return result.to_dict()
        except (asyncio.CancelledError, asyncio.TimeoutError) as exc:
            if mark_cancelled and task_log_id is not None:
                mark_task_log_cancelled(
                    task_log_id,
                    exc,
                    timeout_seconds=timeout_seconds,
                )
            raise

    if requires_task_log_id:

        async def invoke_runner(ctx, *, task_log_id: int, kwargs: dict | None = None):
            return await run_subprocess(kwargs=kwargs, task_log_id=task_log_id)

    elif accepts_kwargs:

        async def invoke_runner(ctx, *, kwargs: dict | None = None):
            return await run_subprocess(kwargs=kwargs)

    else:
        captured_kwargs = dict(fixed_kwargs or {})

        async def invoke_runner(ctx):
            return await run_subprocess(kwargs=captured_kwargs)

    invoke_runner.__name__ = f"{name_prefix}_{_sanitize_task_name(task_name)}"
    return invoke_runner

# ── On-demand job (API → arq worker) ──────────────────────────────


def create_invoke_job_task(task_name: str, task_obj: Task):
    """Create an arq job function that executes an invoke task.

    Used for on-demand API execution via arq worker.
    The worker receives task_log_id to update status transitions.
    """
    arq_job = getattr(task_obj, "arq_job", None) or {}
    return _create_invoke_subprocess_runner(
        task_name,
        task_obj,
        name_prefix="invoke_job",
        require_api_enabled=True,
        tracking_mode="api",
        accepts_kwargs=True,
        requires_task_log_id=True,
        mark_cancelled=True,
        timeout_seconds=arq_job.get("timeout"),
    )


JOB_NAME_PREFIX = "invoke_task:"


def get_invoke_job_name(task_name: str) -> str:
    """Return the arq job name for an invoke task."""
    return f"{JOB_NAME_PREFIX}{task_name}"


def _iter_resolved_invoke_tasks(
    *,
    package_names: Iterable[str] | None = None,
    tasks: list[tuple[str, Task]] | None = None,
):
    yield from resolve_invoke_tasks(package_names=package_names, tasks=tasks)


def _warn_on_remote_fail_closed_default_timeout(
    task_name: str,
    task_obj: Task,
    effective_timeout: Any,
    path_label: str,
) -> None:
    if getattr(task_obj, "resource_policy", None) != "remote_fail_closed":
        return

    if effective_timeout is not None:
        return

    logger.warning(
        "remote_fail_closed task %s %s; the 300-second default applies",
        task_name,
        path_label,
    )


def register_invoke_task_jobs(
    registry,
    *,
    package_names: Iterable[str] | None = None,
    tasks: list[tuple[str, Task]] | None = None,
) -> None:
    """Register api_enabled invoke tasks as arq on-demand jobs."""
    for task_name, task_obj in _iter_resolved_invoke_tasks(
        package_names=package_names,
        tasks=tasks,
    ):
        if not getattr(task_obj, "api_enabled", False):
            continue

        arq_job = getattr(task_obj, "arq_job", None) or {}
        _warn_on_remote_fail_closed_default_timeout(
            task_name,
            task_obj,
            arq_job.get("timeout"),
            "API job executions have no explicit ARQ timeout",
        )
        registry.job(
            create_invoke_job_task(task_name, task_obj),
            name=get_invoke_job_name(task_name),
            timeout=arq_job.get("timeout"),
            max_tries=arq_job.get("max_tries"),
            invoke_task_name=task_name,
        )


# ── Cron job (scheduled execution) ───────────────────────────────


def create_invoke_cron_task(
    task_name: str,
    task_obj: Task,
    *,
    parameters: dict | None = None,
    timeout_seconds: Any = None,
):
    return _create_invoke_subprocess_runner(
        task_name,
        task_obj,
        name_prefix="invoke_cron",
        require_api_enabled=False,
        tracking_mode="task",
        fixed_kwargs=parameters,
        timeout_seconds=timeout_seconds,
        task_log_option_json={"execution_origin": "arq_cron"},
    )


def get_invoke_cron_job_name(task_name: str, arq_cron: dict[str, Any]) -> str:
    """Return the registered arq cron name for an invoke task."""
    return arq_cron.get("name") or task_name


def register_invoke_task_crons(
    registry,
    *,
    package_names: Iterable[str] | None = None,
    tasks: list[tuple[str, Task]] | None = None,
    discovery_failures: list[DiscoveryFailure] | None = None,
) -> None:
    failures = discovery_failures if discovery_failures is not None else []
    for task_name, task_obj in _iter_resolved_invoke_tasks(
        package_names=package_names,
        tasks=tasks,
    ):
        arq_cron = getattr(task_obj, "arq_cron", None)
        if not arq_cron:
            continue
        arq_job = getattr(task_obj, "arq_job", None) or {}
        timeout = _resolve_scheduled_arq_option(arq_cron, arq_job, "timeout")
        _warn_on_remote_fail_closed_default_timeout(
            task_name,
            task_obj,
            timeout,
            "cron executions have no explicit ARQ timeout",
        )

        parameters = _normalize_schedule_parameters(
            task_name,
            task_obj,
            arq_cron,
            "arq_cron",
            failures,
        )
        if parameters is None:
            continue
        registry.cron(
            create_invoke_cron_task(
                task_name,
                task_obj,
                parameters=parameters,
                timeout_seconds=timeout,
            ),
            name=get_invoke_cron_job_name(task_name, arq_cron),
            hour=arq_cron.get("hour"),
            minute=arq_cron.get("minute"),
            timeout=timeout,
            max_tries=_resolve_scheduled_arq_option(arq_cron, arq_job, "max_tries"),
            invoke_task_name=task_name,
        )
    _raise_own_schedule_failures(discovery_failures, failures)


def _schedule_discovery_failure(
    task_name: str,
    task_obj: Task,
    schedule_name: str,
    error: InvalidTaskExecutionParametersError,
) -> DiscoveryFailure:
    return DiscoveryFailure(
        target=task_obj.body.__module__,
        target_type="module",
        exception_type=type(error).__name__,
        message=f"{schedule_name} registration for task '{task_name}' failed: {error}",
    )


def _normalize_schedule_parameters(
    task_name: str,
    task_obj: Task,
    schedule_metadata: Any,
    schedule_name: str,
    failures: list[DiscoveryFailure],
) -> dict[str, Any] | None:
    """Return the validated parameters of a schedule, or ``None`` to skip the task.

    ``schedule_metadata`` is the task's ``arq_cron`` or ``arq_random`` value and
    ``schedule_name`` the name of that attribute. Invalid metadata is appended
    to ``failures`` in strict discovery and logged as an error otherwise. Valid
    parameters are always a dict, which is empty when the schedule declares
    none.
    """
    try:
        return normalize_scheduled_task_parameters(
            task_obj,
            schedule_metadata,
            schedule_name,
        )
    except InvalidTaskExecutionParametersError as exc:
        failure = _schedule_discovery_failure(
            task_name,
            task_obj,
            schedule_name,
            exc,
        )
        if config.discovery_strict:
            failures.append(failure)
        else:
            logger.error(
                # The schedule name is fixed text of the message; the task
                # name and the error are its only arguments.
                f"Skipping {schedule_name} registration for task %s: %s",
                task_name,
                exc,
                extra={"schedule_discovery_failure": failure.to_dict()},
                # Report the registering function, not this helper, as the
                # origin of the record.
                stacklevel=2,
            )
        return None


def _raise_own_schedule_failures(
    discovery_failures: list[DiscoveryFailure] | None,
    failures: list[DiscoveryFailure],
) -> None:
    """End a registration pass: raise ``failures`` in strict discovery.

    ``discovery_failures`` is the list passed to the registering function, if
    any. Whoever passed one raises the failures itself, so this raises only
    when it is ``None``.
    """
    if discovery_failures is None and config.discovery_strict:
        raise_discovery_failures(failures)


def _resolve_scheduled_arq_option(
    arq_cron: dict[str, Any],
    arq_job: dict[str, Any],
    key: str,
) -> Any:
    if key in arq_cron:
        return arq_cron[key]
    return arq_job.get(key)


# ── Random-window schedules (planner cron -> deferred task jobs) ─────────────

RANDOM_JOB_NAME_PREFIX = "invoke_random_task:"
RANDOM_PLANNER_NAME_PREFIX = "invoke_random_planner:"


def get_invoke_random_job_name(task_name: str) -> str:
    """Return the arq deferred execution job name for a random invoke task."""
    return f"{RANDOM_JOB_NAME_PREFIX}{task_name}"


def get_invoke_random_planner_name(task_name: str) -> str:
    """Return the arq planner cron name for a random invoke task."""
    return f"{RANDOM_PLANNER_NAME_PREFIX}{task_name}"


def get_random_deferred_job_id(
    task_name: str,
    window_key: str,
    index: int,
) -> str:
    """Return the stable deferred job id used for idempotent planning."""
    return f"{task_name}:{window_key}:{index}"


def create_invoke_random_task(task_name: str, task_obj: Task):
    """Create an arq job function that executes a random-scheduled task."""
    return _create_invoke_subprocess_runner(
        task_name,
        task_obj,
        name_prefix="invoke_random",
        require_api_enabled=False,
        tracking_mode="task",
        accepts_kwargs=True,
    )


def create_invoke_random_planner_task(
    task_name: str,
    arq_random: dict,
    *,
    parameters: dict | None = None,
    rng: Random | None = None,
    now_factory=None,
):
    """Create an arq cron function that enqueues random deferred executions."""
    runs = arq_random["runs"]
    window_seconds = parse_window_seconds(arq_random["window"])
    deferred_job_name = get_invoke_random_job_name(task_name)
    task_kwargs = dict(parameters or {})

    async def invoke_random_planner(ctx):
        redis = ctx["redis"]
        now = (
            now_factory()
            if now_factory is not None
            else datetime.now(timezone.utc)
        )
        window_start = floor_utc_window_start(now, window_seconds)
        window_key = format_window_key(window_start)
        offsets = generate_random_offsets(runs, window_seconds, rng=rng)
        scheduled = []

        for index, offset in enumerate(offsets):
            job_id = get_random_deferred_job_id(task_name, window_key, index)
            enqueue_kwargs = {"kwargs": dict(task_kwargs)} if task_kwargs else {}
            job = await redis.enqueue_job(
                deferred_job_name,
                **enqueue_kwargs,
                _defer_by=offset,
                _job_id=job_id,
            )
            scheduled.append(
                {
                    "job_id": job_id,
                    "defer_by": offset,
                    "enqueued": job is not None,
                }
            )

        return {
            "task_name": task_name,
            "window_key": window_key,
            "scheduled": scheduled,
        }

    invoke_random_planner.__name__ = (
        f"invoke_random_planner_{_sanitize_task_name(task_name)}"
    )
    return invoke_random_planner


def register_invoke_task_random(
    registry,
    *,
    package_names: Iterable[str] | None = None,
    tasks: list[tuple[str, Task]] | None = None,
    discovery_failures: list[DiscoveryFailure] | None = None,
) -> None:
    failures = discovery_failures if discovery_failures is not None else []
    for task_name, task_obj in _iter_resolved_invoke_tasks(
        package_names=package_names,
        tasks=tasks,
    ):
        arq_random = getattr(task_obj, "arq_random", None)
        if not arq_random:
            continue
        _warn_on_remote_fail_closed_default_timeout(
            task_name,
            task_obj,
            None,
            "arq_random executions do not take a timeout",
        )

        parameters = _normalize_schedule_parameters(
            task_name,
            task_obj,
            arq_random,
            "arq_random",
            failures,
        )
        if parameters is None:
            continue
        registry.job(
            create_invoke_random_task(task_name, task_obj),
            name=get_invoke_random_job_name(task_name),
            scheduled_origin=True,
            invoke_task_name=task_name,
        )

        hour, minute = get_window_start_cron(arq_random["window"])
        registry.cron(
            create_invoke_random_planner_task(
                task_name,
                arq_random,
                parameters=parameters,
            ),
            name=get_invoke_random_planner_name(task_name),
            hour=hour,
            minute=minute,
            invoke_task_name=task_name,
        )
    _raise_own_schedule_failures(discovery_failures, failures)


def resolve_invoke_tasks(
    *,
    package_names: Iterable[str] | None = None,
    tasks: list[tuple[str, Task]] | None = None,
    discovery_failures: list[DiscoveryFailure] | None = None,
) -> list[tuple[str, Task]]:
    """Resolve invoke tasks from explicit tasks or package names."""
    if tasks is not None:
        return list(tasks)
    if package_names is None:
        raise ValueError("package_names or tasks must be provided")
    if discovery_failures is None:
        return list_tasks_from_packages(list(package_names))
    return list_tasks_from_packages(
        list(package_names),
        discovery_failures=discovery_failures,
    )
