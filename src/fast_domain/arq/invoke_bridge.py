from __future__ import annotations

import asyncio
from typing import Iterable

from invoke import Task

from fast_domain.invoke.loader import list_tasks_from_packages
from fast_domain.invoke.service import execute_task_object


# ── On-demand job (API → arq worker) ──────────────────────────────


def create_invoke_job_task(task_name: str, task_obj: Task):
    """Create an arq job function that executes an invoke task.

    Used for on-demand API execution via arq worker.
    The worker receives task_log_id to update status transitions.
    """

    async def invoke_job_runner(ctx, *, task_log_id: int, kwargs: dict | None = None):
        result = await asyncio.to_thread(
            execute_task_object,
            task_obj,
            task_name=task_name,
            kwargs=kwargs or {},
            require_api_enabled=True,
            tracking_mode="api",
            task_log_id=task_log_id,
        )
        return result.to_dict()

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
    if tasks is None:
        if package_names is None:
            raise ValueError("package_names or tasks must be provided")
        tasks = list_tasks_from_packages(list(package_names))

    for task_name, task_obj in tasks:
        if not getattr(task_obj, "api_enabled", False):
            continue

        registry.job(
            create_invoke_job_task(task_name, task_obj),
            name=get_invoke_job_name(task_name),
        )


# ── Cron job (scheduled execution) ───────────────────────────────


def create_invoke_cron_task(task_name: str, task_obj: Task):
    async def invoke_task_runner(ctx):
        result = await asyncio.to_thread(
            execute_task_object,
            task_obj,
            task_name=task_name,
            kwargs={},
            require_api_enabled=False,
            tracking_mode="task",
        )
        return result.to_dict()

    invoke_task_runner.__name__ = (
        f"invoke_cron_{task_name.replace('.', '_').replace('-', '_')}"
    )
    return invoke_task_runner


def register_invoke_task_crons(
    registry,
    *,
    package_names: Iterable[str] | None = None,
    tasks: list[tuple[str, Task]] | None = None,
) -> None:
    if tasks is None:
        if package_names is None:
            raise ValueError("package_names or tasks must be provided")
        tasks = list_tasks_from_packages(list(package_names))

    for task_name, task_obj in tasks:
        arq_cron = getattr(task_obj, "arq_cron", None)
        if not arq_cron:
            continue

        registry.cron(
            create_invoke_cron_task(task_name, task_obj),
            name=arq_cron.get("name") or task_name,
            hour=arq_cron.get("hour"),
            minute=arq_cron.get("minute"),
            timeout=arq_cron.get("timeout"),
            max_tries=arq_cron.get("max_tries"),
        )
