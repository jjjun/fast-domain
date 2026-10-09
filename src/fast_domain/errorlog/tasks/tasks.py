"""Error-log maintenance tasks."""

from datetime import datetime, timedelta, timezone

from repom.database import get_reusable_sync_transaction

from fast_domain.config import config as fast_domain_config
from fast_domain.errorlog.repository import ErrorLogRepository
from fast_domain.invoke import task


def _resolve_retention_days(retention_days: int | None) -> int | None:
    candidate = (
        fast_domain_config.errorlog.retention_days
        if retention_days is None
        else retention_days
    )
    if candidate is None:
        return None

    try:
        resolved = int(candidate)
    except (TypeError, ValueError) as exc:
        raise ValueError("retention_days must be a positive integer") from exc

    if resolved <= 0:
        raise ValueError("retention_days must be a positive integer")
    return resolved


def _cleanup_error_logs(*, retention_days: int | None = None) -> dict:
    resolved_days = _resolve_retention_days(retention_days)
    if resolved_days is None:
        return {"enabled": False, "deleted_count": 0, "retention_days": None}

    cutoff = datetime.now(timezone.utc) - timedelta(days=resolved_days)
    with get_reusable_sync_transaction() as session:
        deleted_count = ErrorLogRepository(session=session).purge_older_than(cutoff)

    return {
        "enabled": True,
        "deleted_count": deleted_count,
        "retention_days": resolved_days,
        "cutoff": cutoff.isoformat(),
    }


@task(track=True, api_enabled=True, arq_cron={"hour": 12, "minute": 7})
def cleanup_error_logs(c, retention_days: int = None):
    """Delete old ErrorLog records when retention is configured."""
    result = _cleanup_error_logs(retention_days=retention_days)
    print(
        "ErrorLog cleanup completed: "
        f"enabled={result['enabled']} "
        f"deleted_count={result['deleted_count']} "
        f"retention_days={result['retention_days']}"
    )
    return result
