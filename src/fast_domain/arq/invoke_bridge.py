from __future__ import annotations

import asyncio
import json
import os
import signal
import sys
import tempfile
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path
from random import Random
from typing import Iterable

from invoke import Task

from fast_domain.invoke.execution_parameters import normalize_scheduled_task_parameters
from fast_domain.invoke.loader import list_tasks_from_packages
from fast_domain.invoke.manager import TaskLogManager
from fast_domain.invoke.schedule import (
    floor_utc_window_start,
    format_window_key,
    generate_random_offsets,
    get_window_start_cron,
    parse_window_seconds,
)
from fast_domain.invoke.service import (
    TaskExecutionResult,
    get_task_tracking_settings,
)

# ── On-demand job (API → arq worker) ──────────────────────────────


def create_invoke_job_task(task_name: str, task_obj: Task):
    """Create an arq job function that executes an invoke task.

    Used for on-demand API execution via arq worker.
    The worker receives task_log_id to update status transitions.
    """

    async def invoke_job_runner(ctx, *, task_log_id: int, kwargs: dict | None = None):
        try:
            result = await _execute_task_in_subprocess(
                task_obj,
                task_name=task_name,
                kwargs=kwargs or {},
                require_api_enabled=True,
                tracking_mode="api",
                task_log_id=task_log_id,
            )
            return result.to_dict()
        except (asyncio.CancelledError, asyncio.TimeoutError) as exc:
            _mark_task_log_cancelled(task_log_id, exc)
            raise

    invoke_job_runner.__name__ = (
        f"invoke_job_{task_name.replace('.', '_').replace('-', '_')}"
    )
    return invoke_job_runner


JOB_NAME_PREFIX = "invoke_task:"


def get_invoke_job_name(task_name: str) -> str:
    """Return the arq job name for an invoke task."""
    return f"{JOB_NAME_PREFIX}{task_name}"


def register_invoke_task_jobs(
    registry,
    *,
    package_names: Iterable[str] | None = None,
    tasks: list[tuple[str, Task]] | None = None,
) -> None:
    """Register api_enabled invoke tasks as arq on-demand jobs."""
    tasks = resolve_invoke_tasks(package_names=package_names, tasks=tasks)

    for task_name, task_obj in tasks:
        if not getattr(task_obj, "api_enabled", False):
            continue

        arq_job = getattr(task_obj, "arq_job", None) or {}
        registry.job(
            create_invoke_job_task(task_name, task_obj),
            name=get_invoke_job_name(task_name),
            timeout=arq_job.get("timeout"),
            max_tries=arq_job.get("max_tries"),
        )


# ── Cron job (scheduled execution) ───────────────────────────────


def create_invoke_cron_task(
    task_name: str,
    task_obj: Task,
    *,
    parameters: dict | None = None,
):
    kwargs = dict(parameters or {})

    async def invoke_task_runner(ctx):
        result = await _execute_task_in_subprocess(
            task_obj,
            task_name=task_name,
            kwargs=dict(kwargs),
            require_api_enabled=False,
            tracking_mode="task",
        )
        return result.to_dict()

    invoke_task_runner.__name__ = (
        f"invoke_cron_{task_name.replace('.', '_').replace('-', '_')}"
    )
    return invoke_task_runner


def _mark_task_log_cancelled(task_log_id: int, exception: BaseException) -> None:
    manager = TaskLogManager(get_task_tracking_settings())
    manager.update_error(
        task_log_id,
        exception,
        "Arq invoke job was cancelled",
    )
    manager.finalize(task_log_id)


def register_invoke_task_crons(
    registry,
    *,
    package_names: Iterable[str] | None = None,
    tasks: list[tuple[str, Task]] | None = None,
) -> None:
    tasks = resolve_invoke_tasks(package_names=package_names, tasks=tasks)

    for task_name, task_obj in tasks:
        arq_cron = getattr(task_obj, "arq_cron", None)
        if not arq_cron:
            continue

        parameters = normalize_scheduled_task_parameters(
            task_obj,
            arq_cron,
            "arq_cron",
        )
        registry.cron(
            create_invoke_cron_task(
                task_name,
                task_obj,
                parameters=parameters,
            ),
            name=arq_cron.get("name") or task_name,
            hour=arq_cron.get("hour"),
            minute=arq_cron.get("minute"),
            timeout=arq_cron.get("timeout"),
            max_tries=arq_cron.get("max_tries"),
        )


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

    async def invoke_random_runner(
        ctx,
        *,
        kwargs: dict | None = None,
        parameters: dict | None = None,
    ):
        # Older deferred Redis jobs may carry scheduled values as "parameters";
        # new planners enqueue them as invoke kwargs.
        task_kwargs = dict(kwargs if kwargs is not None else parameters or {})
        result = await _execute_task_in_subprocess(
            task_obj,
            task_name=task_name,
            kwargs=task_kwargs,
            require_api_enabled=False,
            tracking_mode="task",
        )
        return result.to_dict()

    invoke_random_runner.__name__ = (
        f"invoke_random_{task_name.replace('.', '_').replace('-', '_')}"
    )
    return invoke_random_runner


async def _execute_task_in_subprocess(
    task_obj: Task,
    *,
    task_name: str,
    kwargs: dict,
    require_api_enabled: bool,
    tracking_mode: str,
    task_log_id: int | None = None,
) -> TaskExecutionResult:
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as input_file:
        input_path = Path(input_file.name)
        task_log_id_path = Path(input_file.name + ".task-log-id")
        output_path = Path(input_file.name + ".result")
        json.dump(
            {
                "task_name": task_name,
                "kwargs": kwargs,
                "require_api_enabled": require_api_enabled,
                "tracking_mode": tracking_mode,
                "task_log_id": task_log_id,
                "task_log_id_file": str(task_log_id_path),
                "task_ref": _get_task_ref(task_obj),
            },
            input_file,
        )

    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "fast_domain.arq.invoke_runner",
        "--input",
        str(input_path),
        "--output",
        str(output_path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )

    try:
        stdout, stderr = await process.communicate()
    except (asyncio.CancelledError, asyncio.TimeoutError) as exc:
        _terminate_process_group(process)
        with suppress(asyncio.TimeoutError):
            await asyncio.wait_for(process.wait(), timeout=5)
        if process.returncode is None:
            _kill_process_group(process)
            await process.wait()
        cancelled_task_log_id = task_log_id or _read_task_log_id(task_log_id_path)
        if cancelled_task_log_id is not None:
            _mark_task_log_cancelled(cancelled_task_log_id, exc)
        _unlink_temp_file(output_path)
        raise
    finally:
        _unlink_temp_file(input_path)
        _unlink_temp_file(task_log_id_path)

    try:
        if process.returncode != 0:
            raise RuntimeError(
                "Invoke subprocess failed "
                f"(exit={process.returncode}, stdout={stdout.decode(errors='replace')!r}, "
                f"stderr={stderr.decode(errors='replace')!r})"
            )

        payload = json.loads(output_path.read_text(encoding="utf-8"))
        return TaskExecutionResult(**payload)
    finally:
        _unlink_temp_file(output_path)


def _terminate_process_group(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    with suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGTERM)


def _kill_process_group(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    with suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)


def _read_task_log_id(path: Path) -> int | None:
    try:
        raw_value = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    if not raw_value:
        return None
    return int(raw_value)


def _unlink_temp_file(path: Path) -> None:
    with suppress(FileNotFoundError):
        path.unlink()


def _get_task_ref(task_obj: Task) -> dict[str, str] | None:
    body = getattr(task_obj, "body", None)
    module_name = getattr(body, "__module__", None)
    qualified_name = getattr(body, "__qualname__", None)
    if not module_name or not qualified_name:
        return None
    return {
        "module": module_name,
        "body_qualname": qualified_name,
    }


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
        f"invoke_random_planner_{task_name.replace('.', '_').replace('-', '_')}"
    )
    return invoke_random_planner


def register_invoke_task_random(
    registry,
    *,
    package_names: Iterable[str] | None = None,
    tasks: list[tuple[str, Task]] | None = None,
) -> None:
    tasks = resolve_invoke_tasks(package_names=package_names, tasks=tasks)

    for task_name, task_obj in tasks:
        arq_random = getattr(task_obj, "arq_random", None)
        if not arq_random:
            continue

        parameters = normalize_scheduled_task_parameters(
            task_obj,
            arq_random,
            "arq_random",
        )
        registry.job(
            create_invoke_random_task(task_name, task_obj),
            name=get_invoke_random_job_name(task_name),
            scheduled_origin=True,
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
        )


def resolve_invoke_tasks(
    *,
    package_names: Iterable[str] | None = None,
    tasks: list[tuple[str, Task]] | None = None,
) -> list[tuple[str, Task]]:
    """Resolve invoke tasks from explicit tasks or package names."""
    if tasks is not None:
        return list(tasks)
    if package_names is None:
        raise ValueError("package_names or tasks must be provided")
    return list_tasks_from_packages(list(package_names))
