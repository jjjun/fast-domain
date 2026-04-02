"""Invoke API registry maintenance tasks."""

from fast_domain.invoke import task
from fast_domain.invoke.registry import refresh_task_registry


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
