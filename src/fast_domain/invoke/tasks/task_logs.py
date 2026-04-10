from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fast_domain.config import config as fast_domain_config
from fast_domain.invoke import task
from fast_domain.invoke.repository import TaskLogRepository
from repom.database import get_reusable_sync_transaction


def _resolve_retention_days(retention_days: int | None) -> int:
    candidate = (
        fast_domain_config.tasks.task_log_retention_days
        if retention_days is None
        else retention_days
    )

    try:
        resolved = int(candidate)
    except (TypeError, ValueError) as exc:
        raise ValueError("retention_days must be a positive integer") from exc

    if resolved <= 0:
        raise ValueError("retention_days must be a positive integer")

    return resolved


def _cleanup_task_logs(
    *,
    retention_days: int | None = None,
    include_running: bool = False,
) -> dict:
    resolved_days = _resolve_retention_days(retention_days)
    cutoff = datetime.now(timezone.utc) - timedelta(days=resolved_days)

    with get_reusable_sync_transaction() as session:
        repo = TaskLogRepository(session=session)
        deleted_count = repo.purge_older_than(
            cutoff,
            include_running=include_running,
        )

    return {
        "deleted_count": deleted_count,
        "retention_days": resolved_days,
        "include_running": include_running,
        "cutoff": cutoff.isoformat(),
    }


@task(track=True, api_enabled=True, arq_cron={"hour": 12, "minute": 6})
def cleanup_task_logs(c, retention_days: int = None, include_running: bool = False):
    """Delete old TaskLog records using the configured retention window."""
    result = _cleanup_task_logs(
        retention_days=retention_days,
        include_running=include_running,
    )
    print(
        "TaskLog cleanup completed: "
        f"deleted_count={result['deleted_count']} "
        f"retention_days={result['retention_days']} "
        f"include_running={result['include_running']} "
        f"cutoff={result['cutoff']}"
    )
    return result
