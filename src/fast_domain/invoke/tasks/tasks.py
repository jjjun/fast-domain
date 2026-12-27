"""Invoke API registry maintenance tasks."""

import asyncio
import json
import logging
import time
import uuid
from datetime import datetime, timedelta, timezone

from invoke.exceptions import Exit
from repom.database import get_reusable_sync_transaction

from fast_domain.arq.invoke_bridge import resolve_invoke_tasks
from fast_domain.config import config as fast_domain_config
from fast_domain.errorlog.models import ErrorLog
from fast_domain.invoke import task
from fast_domain.invoke.health import DEFAULT_HEALTH_WINDOW_HOURS
from fast_domain.invoke.manager import TaskLogManager
from fast_domain.invoke.registry import refresh_task_registry
from fast_domain.invoke.remote_resources import RemoteResourceOwnershipService
from fast_domain.invoke.repository import TaskLogRepository
from fast_domain.invoke.service import enqueue_invoke_task, get_cron_configured_tasks
from fast_domain.invoke.triage import (
    DEFAULT_STUCK_THRESHOLD_MINUTES,
    format_task_log_triage,
    get_task_log_triage_payload,
)

_ERRORLOG_SELFTEST_LOGGER = "fast_domain.errorlog.selftest"
_ERRORLOG_SELFTEST_DEFAULT_TIMEOUT_SECONDS = 10.0
_ERRORLOG_SELFTEST_MAX_TIMEOUT_SECONDS = 60.0


@task(track=True)
def refresh_registry(c):
    """Rebuild the cached invoke task registry used by the API."""
    snapshot = refresh_task_registry()
    print(
        "Task registry refreshed: "
        f"tasks={len(snapshot.tasks_by_name)} "
        f"api_enabled={len(snapshot.api_metadata_payload)}"
    )
    return {
        "tasks": len(snapshot.tasks_by_name),
        "api_enabled": len(snapshot.api_metadata_payload),
    }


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


def get_declared_task_timeouts() -> dict[str, dict[str, float]]:
    """Return declared arq timeouts by task name and execution origin."""
    task_timeouts: dict[str, dict[str, float]] = {}
    for task_name, task_obj in resolve_invoke_tasks(
        package_names=fast_domain_config.get_arq_task_packages()
    ):
        arq_cron = getattr(task_obj, "arq_cron", None) or {}
        arq_job = getattr(task_obj, "arq_job", None) or {}
        declared_timeouts = {}
        declared_timeouts_to_add = [("arq_job", arq_job.get("timeout"))]
        if arq_cron:
            declared_timeouts_to_add.append(
                ("arq_cron", arq_cron.get("timeout", arq_job.get("timeout")))
            )
        for origin, timeout in declared_timeouts_to_add:
            if timeout is None or isinstance(timeout, bool):
                continue
            try:
                timeout_seconds = float(timeout)
            except (TypeError, ValueError):
                continue
            if timeout_seconds > 0:
                declared_timeouts[origin] = timeout_seconds
        if declared_timeouts:
            task_timeouts[task_name] = declared_timeouts
    return task_timeouts


@task(track=False)
def reconcile_stale_task_logs(c):
    """Finalize stale active TaskLogs when periodic reconciliation is enabled."""
    if not fast_domain_config.tasks.enable_stale_task_reconciliation:
        return {"enabled": False, "running_task_names": []}

    running_task_names = TaskLogManager.get_running_task_names(
        task_timeouts=get_declared_task_timeouts(),
        stale_timeout_grace_seconds=(
            fast_domain_config.tasks.stale_task_timeout_grace_seconds
        ),
    )
    return {
        "enabled": True,
        "running_task_names": sorted(running_task_names),
    }


@task(track=False)
def task_log_triage(
    c,
    window_hours: float = DEFAULT_HEALTH_WINDOW_HOURS,
    stuck_threshold_minutes: float = DEFAULT_STUCK_THRESHOLD_MINUTES,
    json: bool = False,
):
    """Report Task Log Triage warnings and return a failing status when any exist."""
    payload = get_task_log_triage_payload(
        window_hours=window_hours,
        stuck_threshold_minutes=stuck_threshold_minutes,
    )
    print(_format_json(payload) if json else format_task_log_triage(payload))
    if any(item.get("warnings") for item in payload.get("items", [])):
        raise Exit(code=1)
    return payload


@task(track=False)
def list_remote_resources(c, json: bool = False):
    """List active remote resource ownerships without recovery tokens."""
    with get_reusable_sync_transaction() as session:
        rows = RemoteResourceOwnershipService(session).list_active()
    safe_rows = [
        {key: value for key, value in row.items() if key != "token"}
        for row in rows
    ]
    result = {"count": len(safe_rows), "items": safe_rows}
    if json:
        print(_format_json(result))
    else:
        print(f"Remote resources: {len(safe_rows)}")
        for row in safe_rows:
            print(
                ", ".join(
                    f"{key}={_format_json(row[key])}" for key in sorted(row)
                )
            )
    return result


@task(api_enabled=True)
def errorlog_selftest_probe(c, marker: str):
    """Emit the marked worker warning used by the ErrorLog self-test."""
    logging.getLogger(_ERRORLOG_SELFTEST_LOGGER).warning(
        "ErrorLog capture self-test marker=%s",
        marker,
    )
    return {"marker": marker}


def _errorlog_marker_was_captured(marker: str) -> bool:
    expected_message = f"ErrorLog capture self-test marker={marker}"
    with get_reusable_sync_transaction() as session:
        return (
            session.query(ErrorLog.id)
            .filter(
                ErrorLog.logger_name == _ERRORLOG_SELFTEST_LOGGER,
                ErrorLog.message == expected_message,
            )
            .first()
            is not None
        )


@task
def errorlog_selftest(
    c,
    timeout_seconds: float = _ERRORLOG_SELFTEST_DEFAULT_TIMEOUT_SECONDS,
):
    """Verify that an invoke worker warning reaches the ErrorLog table."""
    if (
        isinstance(timeout_seconds, bool)
        or not 0 < timeout_seconds <= _ERRORLOG_SELFTEST_MAX_TIMEOUT_SECONDS
    ):
        raise ValueError(
            "timeout_seconds must be greater than 0 and no more than "
            f"{_ERRORLOG_SELFTEST_MAX_TIMEOUT_SECONDS:g}"
        )

    marker = f"errorlog-selftest:{uuid.uuid4().hex}"
    refresh_task_registry()
    queued = asyncio.run(
        enqueue_invoke_task("tasks.errorlog-selftest-probe", marker=marker)
    )

    deadline = time.monotonic() + timeout_seconds
    while True:
        if _errorlog_marker_was_captured(marker):
            print(f"ErrorLog self-test passed: task_log_id={queued['task_log_id']}")
            return {
                "captured": True,
                "marker": marker,
                "task_log_id": queued["task_log_id"],
            }

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(0.1, remaining))

    print("ErrorLog self-test failed: worker warning was not captured")
    raise Exit(code=1)


def _format_json(value) -> str:
    return json.dumps(value, indent=2, sort_keys=True)


@task
def inspect_remote_resource(c, resource_key: str):
    """Show a remote_fail_closed resource ownership record without modifying it."""
    with get_reusable_sync_transaction() as session:
        ownership = RemoteResourceOwnershipService(session).get_ownership(resource_key)
        if ownership is None:
            result = {"resource_key": resource_key, "found": False}
        else:
            result = {
                "resource_key": ownership.resource_key,
                "found": True,
                "status": ownership.status,
                "token": ownership.token,
                "host_id": ownership.host_id,
                "task_log_id": ownership.task_log_id,
                "quarantine_reason": ownership.quarantine_reason,
            }
    print(json.dumps(result))
    return result


@task
def recover_remote_resource(
    c,
    resource_key: str,
    expected_token: str,
    actor: str,
    reason: str,
    evidence: str,
    confirmed_stopped: bool = False,
):
    """Operator-only audited recovery after confirming old remote work stopped."""
    with get_reusable_sync_transaction() as session:
        recovered = RemoteResourceOwnershipService(session).recover(
            resource_key=resource_key,
            expected_token=expected_token,
            confirmed_stopped=confirmed_stopped,
            actor=actor,
            reason=reason,
            evidence=evidence,
        )
    if not recovered:
        raise RuntimeError("remote resource was not recovered; token may be stale")
    result = {"resource_key": resource_key, "recovered": True}
    print(json.dumps(result))
    return result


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
