from __future__ import annotations

import asyncio
from typing import Iterable

from invoke import Task

from fast_domain.invoke.loader import list_tasks_from_packages
from fast_domain.invoke.service import execute_task_object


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
