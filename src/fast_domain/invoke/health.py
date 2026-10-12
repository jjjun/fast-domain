"""Task health rollup service."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from statistics import mean
from typing import Any, Iterable

from invoke import Task
from repom.database import get_reusable_sync_transaction
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from fast_domain.invoke.config import resolve_task_log_triage_rule_hooks
from fast_domain.invoke.models import (
    TaskLog,
    TaskStatus,
    cancellation_timed_out,
    is_cancellation_marked,
)
from fast_domain.invoke.registry import (
    TaskRegistryNotReadyError,
    get_task_registry,
    refresh_task_registry,
)
from fast_domain.invoke.repository import TaskLogRepository
from fast_domain.invoke.stale_detection import is_stale_error_type

DEFAULT_HEALTH_WINDOW_HOURS = 24.0
DEFAULT_HEALTH_WINDOW_COUNT = 50
MAX_HEALTH_WINDOW_COUNT = 500
_NEAR_TIMEOUT_RATIO = 0.9
_TIMEOUT_ERROR_TYPES = {"CancelledError", "TimeoutError", "TimeoutException"}
DEFAULT_STUCK_THRESHOLD_MINUTES = 60.0
DEFAULT_SCHEDULED_RUN_OVERDUE_MARGIN = timedelta(minutes=15)
MESSAGE_HEAD_CHARS = 240
_TRIAGE_LOG_ID_LIMIT = 5
_TRIAGE_PAGE_SIZE_FALLBACK = 1000


def get_task_health_payload(
    *,
    task_name: str | None = None,
    only_anomalies: bool = False,
    window_hours: float | None = DEFAULT_HEALTH_WINDOW_HOURS,
    window_count: int = DEFAULT_HEALTH_WINDOW_COUNT,
) -> dict[str, Any]:
    """Return compact health rollups for API-enabled and tracked scheduled tasks."""

    try:
        snapshot = get_task_registry()
    except TaskRegistryNotReadyError:
        snapshot = refresh_task_registry()
    with get_reusable_sync_transaction() as session:
        items = build_task_health_rollups(
            session,
            task_payloads=snapshot.health_metadata_payload,
            tasks_by_name=snapshot.tasks_by_name,
            task_name=task_name,
            only_anomalies=only_anomalies,
            window_hours=window_hours,
            window_count=window_count,
        )
    return {"total": len(items), "items": items}


def build_task_health_rollups(
    session: Session,
    *,
    task_payloads: Iterable[dict[str, Any]],
    tasks_by_name: dict[str, Task] | None = None,
    task_name: str | None = None,
    only_anomalies: bool = False,
    window_hours: float | None = DEFAULT_HEALTH_WINDOW_HOURS,
    window_count: int = DEFAULT_HEALTH_WINDOW_COUNT,
) -> list[dict[str, Any]]:
    """Build one compact health row per task metadata payload."""

    normalized_window_count = clamp_health_window_count(window_count)
    cutoff = _window_cutoff(window_hours)
    rows: list[dict[str, Any]] = []
    payloads = [
        payload
        for payload in task_payloads
        if not task_name or task_name in str(payload.get("name", ""))
    ]
    logs_by_name = _recent_logs_by_task_name(
        session,
        [str(payload.get("name", "")) for payload in payloads],
        cutoff=cutoff,
        limit=normalized_window_count,
    )

    for payload in payloads:
        name = str(payload.get("name", ""))
        row = _build_task_health_row(
            payload,
            logs_by_name.get(name, []),
            task_obj=(tasks_by_name or {}).get(name),
        )
        if only_anomalies and not row["has_anomaly"]:
            continue
        rows.append(row)

    return rows


def _recent_logs_by_task_name(
    session: Session,
    task_names: list[str],
    *,
    cutoff: datetime | None,
    limit: int,
) -> dict[str, list[TaskLog]]:
    """Load each task's recent TaskLogs with one windowed query."""
    names = list(dict.fromkeys(task_names))
    logs_by_name: dict[str, list[TaskLog]] = {name: [] for name in names}
    if not names:
        return logs_by_name

    filters = [TaskLog.task_name.in_(names)]
    if cutoff is not None:
        filters.append(TaskLog.created_at >= cutoff)
    ranked_logs = (
        select(
            TaskLog.id.label("id"),
            func.row_number()
            .over(partition_by=TaskLog.task_name, order_by=TaskLog.id.desc())
            .label("row_number"),
        )
        .where(*filters)
        .subquery()
    )
    logs = session.scalars(
        select(TaskLog)
        .join(ranked_logs, TaskLog.id == ranked_logs.c.id)
        .where(ranked_logs.c.row_number <= limit)
        .order_by(TaskLog.id.desc())
    ).all()
    for log in logs:
        logs_by_name[log.task_name].append(log)
    return logs_by_name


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


def clamp_health_window_count(value: Any) -> int:
    try:
        count = int(value)
    except (TypeError, ValueError):
        return DEFAULT_HEALTH_WINDOW_COUNT
    if count <= 0:
        return DEFAULT_HEALTH_WINDOW_COUNT
    return min(count, MAX_HEALTH_WINDOW_COUNT)


def _window_cutoff(window_hours: float | None) -> datetime | None:
    if window_hours is None:
        return None
    try:
        hours = float(window_hours)
    except (TypeError, ValueError):
        hours = DEFAULT_HEALTH_WINDOW_HOURS
    if hours <= 0:
        return None
    return datetime.now(timezone.utc) - timedelta(hours=hours)


def _build_task_health_row(
    payload: dict[str, Any],
    logs: list[TaskLog],
    *,
    task_obj: Task | None,
) -> dict[str, Any]:
    durations = [
        duration
        for duration in (_duration_seconds(log) for log in logs)
        if duration is not None
    ]
    successes = sum(1 for log in logs if log.status == TaskStatus.success.value)
    errors = sum(
        1
        for log in logs
        if not is_cancellation_marked(log.option_json)
        and (log.status == TaskStatus.error.value or bool(log.error_type))
    )
    error_rate = round(errors / len(logs), 4) if logs else 0.0
    last_log = logs[0] if logs else None
    last_error = next((log for log in logs if log.error_type), None)
    expected_outcome = _copy_mapping(payload.get("expected_outcome"))
    timeout_budget_sec = _timeout_budget_seconds(
        payload=payload,
        task_obj=task_obj,
        expected_outcome=expected_outcome,
    )
    timeout_log = _find_near_timeout_log(
        logs,
        timeout_budget_sec,
        ratio=_near_timeout_ratio(expected_outcome),
    )

    reasons, worst_log_id = _find_anomalies(
        logs=logs,
        error_rate=error_rate,
        max_duration_sec=max(durations) if durations else None,
        expected_outcome=expected_outcome,
        timeout_log=timeout_log,
    )

    return {
        "name": payload.get("name"),
        "doc": payload.get("doc"),
        "short_description": _short_description(payload.get("doc")),
        "api_enabled": bool(payload.get("api_enabled", False)),
        "arq_cron": _copy_mapping(payload.get("arq_cron")),
        "arq_random": _copy_mapping(payload.get("arq_random")),
        "expected_outcome": expected_outcome,
        "last_status": last_log.status if last_log else None,
        "last_run_at": _last_run_at(last_log) if last_log else None,
        "last_duration_sec": _duration_seconds(last_log) if last_log else None,
        "last_log_id": last_log.id if last_log else None,
        "runs": len(logs),
        "successes": successes,
        "errors": errors,
        "error_rate": error_rate,
        "last_error_type": last_error.error_type if last_error else None,
        "avg_duration_sec": round(mean(durations), 3) if durations else None,
        "max_duration_sec": round(max(durations), 3) if durations else None,
        "timeout_budget_sec": timeout_budget_sec,
        "near_timeout": timeout_log is not None,
        "has_anomaly": bool(reasons),
        "reason": "; ".join(reasons),
        "worst_log_id": worst_log_id,
    }


def _copy_mapping(value: Any) -> dict[str, Any] | None:
    return deepcopy(value) if isinstance(value, dict) else None


def _short_description(doc: Any) -> str | None:
    if not isinstance(doc, str) or not doc.strip():
        return None
    first_line = doc.strip().splitlines()[0].strip()
    if len(first_line) <= 160:
        return first_line
    return f"{first_line[:157]}..."


def _duration_seconds(log: TaskLog | None) -> float | None:
    if log is None or log.started_at is None or log.finished_at is None:
        return None
    seconds = (log.finished_at - log.started_at).total_seconds()
    if seconds < 0:
        return None
    return round(seconds, 3)


def normalize_datetime(value: datetime) -> datetime:
    """Return value as timezone-aware UTC, assuming naive values are already UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _last_run_at(log: TaskLog) -> datetime | None:
    return log.started_at or log.created_at


def _timeout_budget_seconds(
    *,
    payload: dict[str, Any],
    task_obj: Task | None,
    expected_outcome: dict[str, Any] | None,
) -> float | None:
    arq_job = getattr(task_obj, "arq_job", None) if task_obj is not None else None
    for source in (
        arq_job,
        payload.get("arq_cron"),
        expected_outcome,
    ):
        if not isinstance(source, dict):
            continue
        budget = _positive_float(source.get("timeout") or source.get("max_duration_sec"))
        if budget is not None:
            return budget
    return None


def _positive_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _nonnegative_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _near_timeout_ratio(expected_outcome: dict[str, Any] | None) -> float:
    if not expected_outcome:
        return _NEAR_TIMEOUT_RATIO
    ratio = _positive_float(expected_outcome.get("near_timeout_ratio"))
    if ratio is None or ratio > 1:
        return _NEAR_TIMEOUT_RATIO
    return ratio


def _find_near_timeout_log(
    logs: list[TaskLog],
    timeout_budget_sec: float | None,
    *,
    ratio: float,
) -> TaskLog | None:
    for log in logs:
        duration = _duration_seconds(log)
        if timeout_budget_sec is not None and duration is not None:
            if duration >= timeout_budget_sec * ratio:
                return log
        if log.error_type in _TIMEOUT_ERROR_TYPES:
            if is_cancellation_marked(log.option_json) and not cancellation_timed_out(
                log.option_json
            ):
                continue
            return log
    return None


def _find_anomalies(
    *,
    logs: list[TaskLog],
    error_rate: float,
    max_duration_sec: float | None,
    expected_outcome: dict[str, Any] | None,
    timeout_log: TaskLog | None,
) -> tuple[list[str], int | None]:
    reasons: list[str] = []
    worst_log_id: int | None = None
    last_meaningful_log = next(
        (log for log in logs if not is_cancellation_marked(log.option_json)),
        None,
    )

    if (
        last_meaningful_log is not None
        and last_meaningful_log.status != TaskStatus.success.value
    ):
        reasons.append(f"last_status={last_meaningful_log.status}")
        worst_log_id = last_meaningful_log.id

    if error_rate > 0:
        reasons.append(f"error_rate={error_rate:.0%}")
        worst_log_id = worst_log_id or _first_error_log_id(logs)

    if timeout_log is not None:
        reasons.append("near_timeout")
        worst_log_id = worst_log_id or timeout_log.id

    if expected_outcome:
        max_expected_duration = _positive_float(expected_outcome.get("max_duration_sec"))
        if (
            max_expected_duration is not None
            and max_duration_sec is not None
            and max_duration_sec > max_expected_duration
        ):
            reasons.append(
                f"max_duration_sec={max_duration_sec:.3f} exceeds expected {max_expected_duration:g}"
            )
            worst_log_id = worst_log_id or _max_duration_log_id(logs)

        max_error_rate = _nonnegative_float(expected_outcome.get("max_error_rate"))
        if max_error_rate is not None and error_rate > max_error_rate:
            reasons.append(f"error_rate exceeds expected {max_error_rate:.0%}")
            worst_log_id = worst_log_id or _first_error_log_id(logs)

        outcome_reason, outcome_log_id = _find_outcome_anomaly(
            logs,
            expected_outcome,
        )
        if outcome_reason:
            reasons.append(outcome_reason)
            worst_log_id = worst_log_id or outcome_log_id

    return reasons, worst_log_id


def _first_error_log_id(logs: list[TaskLog]) -> int | None:
    for log in logs:
        if is_cancellation_marked(log.option_json):
            continue
        if log.status == TaskStatus.error.value or log.error_type:
            return log.id
    return None


def _max_duration_log_id(logs: list[TaskLog]) -> int | None:
    best_log_id: int | None = None
    best_duration = -1.0
    for log in logs:
        duration = _duration_seconds(log)
        if duration is not None and duration > best_duration:
            best_duration = duration
            best_log_id = log.id
    return best_log_id


def _find_outcome_anomaly(
    logs: list[TaskLog],
    expected_outcome: dict[str, Any],
) -> tuple[str | None, int | None]:
    if expected_outcome.get("flag_result_anomaly"):
        for log in logs:
            result = _task_result(log)
            if result and result.get("has_anomaly"):
                return "result_has_anomaly", log.id

    if expected_outcome.get("no_mismatches"):
        for log in logs:
            result = _task_result(log)
            mismatches = _positive_float(result.get("mismatches") if result else None)
            if mismatches is not None and mismatches > 0:
                return "mismatches>0", log.id

    for field_name, expectation_name in (
        ("processed", "expects_processed_gt_zero"),
        ("created", "expects_created_gt_zero"),
    ):
        if not expected_outcome.get(expectation_name):
            continue
        required_runs = int(expected_outcome.get("consecutive_zero_runs") or 1)
        reason, log_id = _find_consecutive_zero_result(
            logs,
            field_name=field_name,
            required_runs=max(required_runs, 1),
        )
        if reason:
            return reason, log_id

    return None, None


def _task_result(log: TaskLog) -> dict[str, Any] | None:
    option_json = log.option_json
    if not isinstance(option_json, dict):
        return None
    result = option_json.get("result")
    return result if isinstance(result, dict) else None


def _find_consecutive_zero_result(
    logs: list[TaskLog],
    *,
    field_name: str,
    required_runs: int,
) -> tuple[str | None, int | None]:
    seen = 0
    latest_log_id: int | None = None
    for log in logs:
        result = _task_result(log)
        if result is None or field_name not in result:
            break
        value = _positive_float(result.get(field_name))
        if value is None:
            if result.get(field_name) == 0:
                value = 0.0
            else:
                break
        if value != 0:
            break
        seen += 1
        latest_log_id = latest_log_id or log.id
        if seen >= required_runs:
            return f"{field_name}=0 for {required_runs} run(s)", latest_log_id
    return None, None
