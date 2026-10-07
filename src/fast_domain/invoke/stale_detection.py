"""TaskLog stale-state detection and ARQ status reconciliation."""

import logging
from datetime import datetime
from typing import Iterable

from fast_domain.invoke.models import TaskLog, TaskStatus

logger = logging.getLogger(__name__)

ACTIVE_ARQ_JOB_STATUSES = frozenset({"deferred", "queued", "in_progress"})
STALE_ARQ_JOB_STATUSES = frozenset({"complete", "not_found"})

STALE_ARQ_JOB_ERROR_TYPE = "StaleArqJob"
STALE_TASK_PROCESS_ERROR_TYPE = "StaleTaskProcess"
STALE_TASK_TIMEOUT_ERROR_TYPE = "StaleTaskTimeout"

STALE_ERROR_TYPES: frozenset[str] = frozenset(
    {
        STALE_ARQ_JOB_ERROR_TYPE,
        STALE_TASK_PROCESS_ERROR_TYPE,
        STALE_TASK_TIMEOUT_ERROR_TYPE,
    }
)


def is_stale_error_type(error_type: str | None) -> bool:
    """Return True if error_type is one of the stale-finalization error types."""
    return error_type in STALE_ERROR_TYPES


def get_arq_job_statuses(arq_job_ids: Iterable[str]) -> dict[str, str | None]:
    """Return ARQ statuses using one Redis client and one pipeline."""
    job_ids = list(dict.fromkeys(arq_job_ids))
    if not job_ids:
        return {}

    try:
        from arq.jobs import (
            default_queue_name,
            in_progress_key_prefix,
            result_key_prefix,
            timestamp_ms,
        )
        from redis import Redis
        from repom.config import config as repom_config
    except Exception as exc:
        logger.warning("Failed to reconcile arq jobs; trusting TaskLog state: %s", exc)
        return {job_id: None for job_id in job_ids}

    connection_kwargs = repom_config.redis_connection_kwargs()
    try:
        redis = Redis(**connection_kwargs)
        try:
            with redis.pipeline(transaction=True) as pipeline:
                for job_id in job_ids:
                    pipeline.exists(result_key_prefix + job_id)
                    pipeline.exists(in_progress_key_prefix + job_id)
                    pipeline.zscore(default_queue_name, job_id)
                results = pipeline.execute()
        finally:
            redis.close()
    except Exception as exc:
        logger.warning("Failed to reconcile arq jobs; trusting TaskLog state: %s", exc)
        return {job_id: None for job_id in job_ids}

    now_ms = timestamp_ms()
    statuses: dict[str, str] = {}
    for index, job_id in enumerate(job_ids):
        is_complete, is_in_progress, score = results[index * 3 : index * 3 + 3]
        if is_complete:
            statuses[job_id] = "complete"
        elif is_in_progress:
            statuses[job_id] = "in_progress"
        elif score:
            statuses[job_id] = "deferred" if score > now_ms else "queued"
        else:
            statuses[job_id] = "not_found"
    return statuses


def mark_stale_arq_log(log: TaskLog, *, now: datetime, arq_status: str) -> None:
    """Finalize a TaskLog whose ARQ job no longer exists or is complete."""
    log.status = TaskStatus.error.value
    log.finished_at = now
    log.error_type = STALE_ARQ_JOB_ERROR_TYPE
    log.message = (
        f"Arq job '{log.arq_job_id}' is no longer active "
        f"(status: {arq_status}); finalized stale TaskLog."
    )


def mark_stale_process_log(log: TaskLog, *, now: datetime) -> None:
    """Finalize a TaskLog whose recorded process no longer runs."""
    log.status = TaskStatus.error.value
    log.finished_at = now
    log.error_type = STALE_TASK_PROCESS_ERROR_TYPE
    log.message = (
        f"Task '{log.task_name}' process with PID {log.pid} is no longer running; "
        "finalized stale TaskLog."
    )


def mark_stale_timeout_log(
    log: TaskLog,
    *,
    now: datetime,
    timeout_seconds: float,
    grace_seconds: float,
) -> None:
    """Finalize a TaskLog that exceeded its declared execution timeout."""
    log.status = TaskStatus.error.value
    log.finished_at = now
    log.error_type = STALE_TASK_TIMEOUT_ERROR_TYPE
    log.message = (
        f"Task '{log.task_name}' exceeded its declared timeout of "
        f"{timeout_seconds:g} seconds plus {grace_seconds:g} seconds grace; "
        "finalized stale TaskLog."
    )
