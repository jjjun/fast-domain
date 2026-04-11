"""Invoke API registry maintenance tasks."""

from fast_domain.config import config as fast_domain_config
from fast_domain.invoke import task
from fast_domain.invoke.registry import refresh_task_registry
from fast_domain.invoke.service import get_cron_configured_tasks


@task(track=True)
def refresh_registry(c):
    """Rebuild the cached invoke task registry used by the API."""
    snapshot = refresh_task_registry()
    print(
        "Task registry refreshed: "
        f"tasks={len(snapshot.tasks_by_name)} "
        f"api_enabled={len(snapshot.api_metadata)}"
    )
    return {
        "tasks": len(snapshot.tasks_by_name),
        "api_enabled": len(snapshot.api_metadata),
    }


def _format_cron_metadata(arq_cron: dict) -> str:
    hour = arq_cron.get("hour")
    minute = arq_cron.get("minute")

    hour_values = [hour] if isinstance(hour, int) else sorted(hour) if isinstance(hour, set) else []
    minute_values = [minute] if isinstance(minute, int) else sorted(minute) if isinstance(minute, set) else []

    if hour_values and minute_values:
        return ", ".join(
            f"{hour_value:02d}:{minute_value:02d}"
            for hour_value in hour_values
            for minute_value in minute_values
        )
    if hour_values:
        return ", ".join(f"{hour_value:02d}:--" for hour_value in hour_values)
    if minute_values:
        return "every hour at " + ", ".join(f":{minute_value:02d}" for minute_value in minute_values)

    ordered_keys = ("name", "timeout", "max_tries")
    extra = " ".join(f"{key}={arq_cron[key]}" for key in ordered_keys if key in arq_cron)
    return extra or "schedule not specified"


def _cron_sort_key(arq_cron: dict) -> tuple[int, int, int, str]:
    hour = arq_cron.get("hour")
    minute = arq_cron.get("minute")

    hour_values = [hour] if isinstance(hour, int) else sorted(hour) if isinstance(hour, set) else []
    minute_values = [minute] if isinstance(minute, int) else sorted(minute) if isinstance(minute, set) else []

    if hour_values and minute_values:
        return (0, hour_values[0], minute_values[0], "")
    if hour_values:
        return (0, hour_values[0], 99, "")
    if minute_values:
        return (1, 99, minute_values[0], "")
    return (2, 99, 99, "")


@task
def list_cron(c):
    """List invoke tasks that declare arq_cron metadata."""
    task_packages = fast_domain_config.get_arq_task_packages()
    cron_tasks = get_cron_configured_tasks()

    print(f"Resolved arq task packages: {task_packages}")
    print(f"Found {len(cron_tasks)} cron-configured task(s).")

    if not cron_tasks:
        return {
            "task_packages": task_packages,
            "count": 0,
            "tasks": [],
        }

    sorted_cron_tasks = sorted(
        cron_tasks,
        key=lambda metadata: (
            _cron_sort_key(metadata.arq_cron or {}),
            metadata.name,
        ),
    )

    time_width = max(len("time"), *(len(_format_cron_metadata(task.arq_cron or {})) for task in sorted_cron_tasks))

    print("Registered cron tasks:")
    print(f"{'time'.ljust(time_width)} | task")
    print(f"{'-' * time_width}-+-{'-' * 4}")
    for metadata in sorted_cron_tasks:
        cron_text = _format_cron_metadata(metadata.arq_cron or {})
        print(f"{cron_text.ljust(time_width)} | {metadata.name}")

    return {
        "task_packages": task_packages,
        "count": len(sorted_cron_tasks),
        "tasks": [metadata.to_dict() for metadata in sorted_cron_tasks],
    }
