"""Task log triage: full-window warning checks over each task's TaskLogs.

Holds the triage payload builder and its text renderer, the built-in warning
rules, and the public ``arq_cron`` cadence helpers the rules use. A triage row
takes its run counts from the health row that ``fast_domain.invoke.health``
builds, so this module imports that module. ``fast_domain.invoke.health`` does
not import this module when it is imported.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

from repom.database import get_reusable_sync_transaction
from sqlalchemy.orm import Session

from fast_domain.invoke.config import resolve_task_log_triage_rule_hooks
from fast_domain.invoke.health import (
    DEFAULT_HEALTH_WINDOW_HOURS,
    _build_task_health_row,
    _copy_mapping,
    _positive_float,
    normalize_datetime,
)
from fast_domain.invoke.models import TaskLog, TaskStatus, is_cancellation_marked
from fast_domain.invoke.registry import (
    TaskRegistryNotReadyError,
    get_task_registry,
    refresh_task_registry,
)
from fast_domain.invoke.repository import TaskLogRepository
from fast_domain.invoke.stale_detection import is_stale_error_type

__all__ = [
    "DEFAULT_SCHEDULED_RUN_OVERDUE_MARGIN",
    "DEFAULT_STUCK_THRESHOLD_MINUTES",
    "MESSAGE_HEAD_CHARS",
    "build_task_log_triage",
    "cron_minute_slots",
    "expected_cron_firings",
    "format_task_log_triage",
    "get_task_log_triage_payload",
    "min_cron_interval",
]

DEFAULT_STUCK_THRESHOLD_MINUTES = 60.0
DEFAULT_SCHEDULED_RUN_OVERDUE_MARGIN = timedelta(minutes=15)
MESSAGE_HEAD_CHARS = 240
_TRIAGE_LOG_ID_LIMIT = 5
_TRIAGE_PAGE_SIZE_FALLBACK = 1000


def get_task_log_triage_payload(
    *,
    window_hours: float = DEFAULT_HEALTH_WINDOW_HOURS,
    stuck_threshold_minutes: float = DEFAULT_STUCK_THRESHOLD_MINUTES,
    overdue_margin: timedelta = DEFAULT_SCHEDULED_RUN_OVERDUE_MARGIN,
) -> dict[str, Any]:
    """Return full-window triage for API-enabled and tracked scheduled tasks."""

    try:
        snapshot = get_task_registry()
    except TaskRegistryNotReadyError:
        snapshot = refresh_task_registry()
    with get_reusable_sync_transaction() as session:
        items = build_task_log_triage(
            session,
            task_payloads=snapshot.health_metadata_payload,
            window_hours=window_hours,
            stuck_threshold_minutes=stuck_threshold_minutes,
            overdue_margin=overdue_margin,
        )
    return {"total": len(items), "window_hours": window_hours, "items": items}


def format_task_log_triage(payload: dict[str, Any], *, verbose: bool = False) -> str:
    """Render every triage row and warning as readable text."""
    lines = [
        "Task Log Triage: "
        + " ".join(
            f"{key}={_format_triage_value(payload[key])}"
            for key in sorted(payload)
            if key != "items"
        )
    ]
    for item in payload.get("items", []):
        warnings = item.get("warnings", [])
        status = "WARNING" if warnings or item.get("ok") is False else "OK"
        name = item.get("name", "<unnamed>")
        fields = [key for key in sorted(item) if key not in {"name", "warnings"}]
        if verbose:
            lines.append(f"{name}: {status}")
            lines.extend(
                f"  {key}={_format_triage_value(item[key])}" for key in fields
            )
        else:
            details = " ".join(
                f"{key}={_format_triage_value(item[key])}" for key in fields
            )
            lines.append(f"{name}: {status}" + (f" | {details}" if details else ""))
        for warning in warnings:
            warning_fields = [
                key for key in ("type", "count", "log_ids") if key in warning
            ]
            warning_fields.extend(
                sorted(key for key in warning if key not in warning_fields)
            )
            rendered_warning = " ".join(
                f"{key}={_format_triage_value(warning[key])}"
                for key in warning_fields
            )
            lines.append(f"  warning: {rendered_warning}")
    return "\n".join(lines)


def _format_triage_value(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def build_task_log_triage(
    session: Session,
    *,
    task_payloads: Iterable[dict[str, Any]],
    window_hours: float = DEFAULT_HEALTH_WINDOW_HOURS,
    stuck_threshold_minutes: float = DEFAULT_STUCK_THRESHOLD_MINUTES,
    overdue_margin: timedelta = DEFAULT_SCHEDULED_RUN_OVERDUE_MARGIN,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Build full-window task log triage rows without per-task count limits."""

    window_end = normalize_datetime(now) if now is not None else datetime.now(timezone.utc)
    normalized_hours = _positive_float(window_hours) or DEFAULT_HEALTH_WINDOW_HOURS
    window_start = window_end - timedelta(hours=normalized_hours)
    threshold_minutes = _positive_float(stuck_threshold_minutes) or DEFAULT_STUCK_THRESHOLD_MINUTES
    repo = TaskLogRepository(session=session)
    rows: list[dict[str, Any]] = []
    payloads = list(task_payloads)
    names = [str(payload.get("name", "")) for payload in payloads]
    logs_by_name: dict[str, list[TaskLog]] = {name: [] for name in names}
    if names:
        all_logs = _fetch_full_window_logs(repo, names=names, window_start=window_start)
        for log in all_logs:
            logs_by_name.setdefault(log.task_name, []).append(log)

    from fast_domain.config import config

    rule_hooks = resolve_task_log_triage_rule_hooks(
        config.tasks.triage_rule_hooks
    )
    for payload in payloads:
        name = str(payload.get("name", ""))
        logs = logs_by_name[name]
        health_row = _build_task_health_row(payload, logs, task_obj=None)
        warnings = _find_triage_warnings(
            logs,
            arq_cron=_copy_mapping(payload.get("arq_cron")),
            window_start=window_start,
            window_end=window_end,
            stuck_threshold=timedelta(minutes=threshold_minutes),
            overdue_margin=overdue_margin,
        )
        error_logs = [
            log
            for log in logs
            if not is_cancellation_marked(log.option_json)
            and (log.status == TaskStatus.error.value or bool(log.error_type))
        ]
        row = {
            "name": name,
            "api_enabled": health_row["api_enabled"],
            "runs": len(logs),
            "successes": health_row["successes"],
            "errors": health_row["errors"],
            "status_counts": _status_counts(logs),
            "error_log_ids": _representative_log_ids(error_logs),
            "warnings": warnings,
            "ok": not warnings,
        }
        for rule_hook in rule_hooks:
            added_warnings = rule_hook(row, logs)
            if not isinstance(added_warnings, list):
                raise TypeError("Task Log Triage hooks must return a list of warnings")
            for warning in added_warnings:
                if not isinstance(warning, dict) or not {"type", "count"}.issubset(
                    warning
                ):
                    raise ValueError(
                        "Task Log Triage hook warnings must be dictionaries with type and count"
                    )
            row["warnings"].extend(added_warnings)
            row["ok"] = not row["warnings"]
        rows.append(row)

    return rows


def _fetch_full_window_logs(
    repo: TaskLogRepository,
    *,
    names: list[str],
    window_start: datetime,
    page_size: int | None = None,
) -> list[TaskLog]:
    """Load every TaskLog in the window and keep the newest logs first."""
    size = page_size or repo.max_limit or _TRIAGE_PAGE_SIZE_FALLBACK
    base_filters = [TaskLog.task_name.in_(names), TaskLog.created_at >= window_start]
    logs = repo.find_all(filters=base_filters, page_size=size)
    logs.reverse()
    return logs


def expected_cron_firings(
    arq_cron: dict[str, Any] | None,
    *,
    window_start: datetime,
    window_end: datetime,
) -> int | None:
    """Return the number of configured UTC cron firings in a time window."""

    if not arq_cron:
        return None
    hours = _cron_values(arq_cron.get("hour"), minimum=0, maximum=23)
    minutes = _cron_values(arq_cron.get("minute"), minimum=0, maximum=59)
    if hours is None or minutes is None:
        return None

    window_start = normalize_datetime(window_start)
    window_end = normalize_datetime(window_end)
    current = window_start.replace(second=0, microsecond=0)
    if current < window_start:
        current += timedelta(minutes=1)
    end = window_end
    count = 0
    while current < end:
        if current.hour in hours and current.minute in minutes:
            count += 1
        current += timedelta(minutes=1)
    return count


def cron_minute_slots(value: Any, *, minimum: int, maximum: int) -> set[int] | None:
    """Return the set of configured cron slot values, or None if unparseable."""
    if value is None:
        return set(range(minimum, maximum + 1))
    values = value if isinstance(value, (list, set, tuple)) else [value]
    normalized: set[int] = set()
    for item in values:
        if isinstance(item, bool):
            return None
        try:
            number = int(item)
        except (TypeError, ValueError):
            return None
        if number < minimum or number > maximum:
            return None
        normalized.add(number)
    return normalized


_cron_values = cron_minute_slots


def min_cron_interval(arq_cron: dict[str, Any] | None) -> timedelta | None:
    """Return the minimum gap between configured `arq_cron` firings, if any."""

    if not arq_cron:
        return None
    hours = cron_minute_slots(arq_cron.get("hour"), minimum=0, maximum=23)
    minutes = cron_minute_slots(arq_cron.get("minute"), minimum=0, maximum=59)
    if hours is None or minutes is None:
        return None

    slots = sorted({hour * 60 + minute for hour in hours for minute in minutes})
    if not slots:
        return None
    if len(slots) == 1:
        return timedelta(days=1)

    gaps = [second - first for first, second in zip(slots, slots[1:])]
    gaps.append(slots[0] + 24 * 60 - slots[-1])
    return timedelta(minutes=min(gaps))


def _find_triage_warnings(
    logs: list[TaskLog],
    *,
    arq_cron: dict[str, Any] | None,
    window_start: datetime,
    window_end: datetime,
    stuck_threshold: timedelta,
    overdue_margin: timedelta = DEFAULT_SCHEDULED_RUN_OVERDUE_MARGIN,
) -> list[dict[str, Any]]:
    warnings: list[dict[str, Any]] = []
    in_flight_logs = [
        log
        for log in logs
        if log.status in {TaskStatus.queued.value, TaskStatus.running.value}
    ]
    stuck_logs: list[TaskLog] = []
    pending_logs: list[TaskLog] = []
    for log in in_flight_logs:
        if _log_age_exceeds(log, window_end, stuck_threshold):
            stuck_logs.append(log)
        else:
            pending_logs.append(log)
    if stuck_logs:
        warnings.append(_triage_warning("stuck_task_log", stuck_logs))

    empty_diagnostic_logs = [
        log
        for log in logs
        if log.status == TaskStatus.error.value and _has_empty_error_diagnostics(log)
    ]
    if empty_diagnostic_logs:
        warnings.append(_triage_warning("empty_error_diagnostics", empty_diagnostic_logs))

    stale_logs_by_type: dict[str, list[TaskLog]] = {}
    for log in logs:
        if is_stale_error_type(log.error_type):
            stale_logs_by_type.setdefault(log.error_type, []).append(log)
    for error_type in sorted(stale_logs_by_type):
        stale_warning = _triage_warning("stale_finalization", stale_logs_by_type[error_type])
        stale_warning["error_type"] = error_type
        warnings.append(stale_warning)

    expected = expected_cron_firings(
        arq_cron,
        window_start=window_start,
        window_end=window_end,
    )
    if expected is not None:
        if len(logs) < expected:
            warnings.append(
                _triage_warning(
                    "missing_cron_runs",
                    logs,
                    count=expected - len(logs),
                )
            )
        successes = [log for log in logs if log.status == TaskStatus.success.value]
        observed = len(successes) + len(pending_logs)
        delta = observed - expected
        if delta != 0:
            warning = _triage_warning(
                "cron_success_count_mismatch",
                logs,
                count=abs(delta),
            )
            warning.update(expected=expected, observed=observed, delta=delta)
            warnings.append(warning)

    interval = min_cron_interval(arq_cron)
    if interval is not None and logs:
        newest_log = logs[0]
        if _log_age_exceeds(newest_log, window_end, interval + overdue_margin):
            warnings.append(_triage_warning("scheduled_run_overdue", [newest_log]))

    return warnings


def _log_age_exceeds(log: TaskLog, now: datetime, threshold: timedelta) -> bool:
    reference = log.started_at or log.created_at
    return reference is not None and now - reference >= threshold


def _has_empty_error_diagnostics(log: TaskLog) -> bool:
    message_head = (log.message or "")[:MESSAGE_HEAD_CHARS]
    option_json = log.option_json if isinstance(log.option_json, dict) else {}
    return not log.error_type and not message_head.strip() and not option_json.get("traceback")


def _status_counts(logs: list[TaskLog]) -> dict[str, int]:
    return {
        status.value: sum(1 for log in logs if log.status == status.value)
        for status in TaskStatus
    }


def _triage_warning(
    warning_type: str,
    logs: list[TaskLog],
    *,
    count: int | None = None,
) -> dict[str, Any]:
    return {
        "type": warning_type,
        "count": len(logs) if count is None else count,
        "log_ids": _representative_log_ids(logs),
    }


def _representative_log_ids(logs: list[TaskLog]) -> list[int]:
    return [log.id for log in logs[:_TRIAGE_LOG_ID_LIMIT]]
