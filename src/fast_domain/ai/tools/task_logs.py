"""Built-in read-only MCP tools for task log investigation.

These tools are thin presentation adapters: they delegate to the existing
invoke repository layer (``TaskLogRepository`` + ``TaskLogFilterParams``) and
return agent-safe views of the existing ``TaskLog.to_dict()`` serialization, so
filtering stays identical to the REST API under ``fast_domain.invoke.api``.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from repom.database import get_reusable_sync_transaction

from fast_domain.ai.registry import mcp_tool
from fast_domain.ai.tools import READS_LOGS
from fast_domain.invoke.health import (
    DEFAULT_HEALTH_WINDOW_COUNT,
    DEFAULT_HEALTH_WINDOW_HOURS,
    MAX_HEALTH_WINDOW_COUNT,
    get_task_health_payload,
)
from fast_domain.invoke.models import TaskLog
from fast_domain.invoke.repository import TaskLogFilterParams, TaskLogRepository
from fast_domain.invoke.views import raw_task_log_view, safe_task_log_view

_DEFAULT_LIST_LIMIT = 50
_MAX_LIST_LIMIT = 500
_DEFAULT_SUMMARY_WINDOW_COUNT = 500
_MAX_MESSAGE_MAX_CHARS = 10000


def _clamp_limit(value: Any, *, default: int, maximum: int) -> int:
    try:
        limit = int(value)
    except (TypeError, ValueError):
        return default
    if limit <= 0:
        return default
    return min(limit, maximum)


def _window_cutoff(window_hours: Any) -> datetime:
    return datetime.now(timezone.utc) - timedelta(hours=float(window_hours))


def _build_filter_params(arguments: Dict[str, Any]) -> TaskLogFilterParams:
    """Build TaskLogFilterParams from tool arguments (same semantics as REST)."""
    return TaskLogFilterParams(
        task_name=arguments.get("task_name"),
        status=arguments.get("status"),
        error_only=arguments.get("error_only"),
        created_at_from=arguments.get("created_at_from"),
        created_at_to=arguments.get("created_at_to"),
        exclude_task_names=arguments.get("exclude_task_names") or [],
        exclude_task_name_patterns=arguments.get("exclude_task_name_patterns") or [],
    )


@mcp_tool(
    name="list_task_logs",
    description=(
        "List recent task execution logs with the same filter semantics as the "
        "REST task log endpoint: task name substring, status, error-only, "
        "exact-name exclusion, whole-name wildcard pattern exclusion, and "
        "pagination. Results are ordered newest first."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "task_name": {
                "type": "string",
                "description": "Substring match on task name.",
            },
            "status": {
                "type": "string",
                "enum": ["queued", "running", "success", "error"],
                "description": "Filter by execution status.",
            },
            "error_only": {
                "type": "boolean",
                "description": "When true, return only logs that recorded an error.",
            },
            "exclude_task_names": {
                "type": "array",
                "maxItems": 100,
                "items": {"type": "string", "maxLength": 256},
                "description": "Exact task names to exclude. Each value is limited to 256 characters.",
            },
            "exclude_task_name_patterns": {
                "type": "array",
                "maxItems": 100,
                "items": {"type": "string", "maxLength": 256},
                "description": (
                    "Whole-name wildcard patterns to exclude. '*' matches zero "
                    "or more characters. Each value is limited to 256 characters "
                    "and 8 '*' wildcards."
                ),
            },
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": _MAX_LIST_LIMIT,
                "description": f"Max rows to return (default {_DEFAULT_LIST_LIMIT}).",
            },
            "window_hours": {
                "type": "number",
                "minimum": 0,
                "description": "Only include logs created within the last N hours.",
            },
            "message_max_chars": {
                "type": "integer",
                "minimum": 0,
                "maximum": _MAX_MESSAGE_MAX_CHARS,
                "description": (
                    "Accepted for compatibility; log text is not returned by "
                    "this tool."
                ),
            },
            "offset": {
                "type": "integer",
                "minimum": 0,
                "description": "Number of rows to skip for pagination.",
            },
            "include_count": {
                "type": "boolean",
                "description": "When true (default), include the total match count.",
            },
        },
        "additionalProperties": False,
    },
    annotations=READS_LOGS,
)
def list_task_logs(arguments: Dict[str, Any]) -> Dict[str, Any]:
    filter_arguments = dict(arguments)
    if arguments.get("window_hours") is not None:
        filter_arguments["created_at_from"] = _window_cutoff(arguments["window_hours"])
    params = _build_filter_params(filter_arguments)
    limit = _clamp_limit(
        arguments.get("limit"), default=_DEFAULT_LIST_LIMIT, maximum=_MAX_LIST_LIMIT
    )
    try:
        offset = max(int(arguments.get("offset", 0)), 0)
    except (TypeError, ValueError):
        offset = 0
    include_count = arguments.get("include_count", True)

    with get_reusable_sync_transaction() as session:
        repo = TaskLogRepository(session=session)
        logs = repo.find(params=params, limit=limit, offset=offset)
        result: Dict[str, Any] = {
            "items": [
                safe_task_log_view(log) for log in logs
            ],
            "limit": limit,
            "offset": offset,
        }
        if include_count:
            result["total"] = repo.count_by_params(params)
        return result


@mcp_tool(
    name="get_task_log",
    description=(
        "Fetch a single task log by id. Raw log content is omitted by default; "
        "pass include_raw=true to receive it quarantined as untrusted data."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "log_id": {
                "type": "integer",
                "description": "TaskLog id to fetch.",
            },
            "include_raw": {
                "type": "boolean",
                "description": "Include quarantined raw message and option data.",
            },
        },
        "required": ["log_id"],
        "additionalProperties": False,
    },
    annotations=READS_LOGS,
)
def get_task_log(arguments: Dict[str, Any]) -> Dict[str, Any]:
    log_id = int(arguments["log_id"])
    with get_reusable_sync_transaction() as session:
        repo = TaskLogRepository(session=session)
        log = repo.get_by_id(log_id)
        if log is None:
            return {"found": False, "log_id": log_id, "item": None}
        result = {"found": True, "log_id": log_id, "item": safe_task_log_view(log)}
        if arguments.get("include_raw", False):
            result["raw"] = raw_task_log_view(log)
        return result


@mcp_tool(
    name="summarize_task_log_failures",
    description=(
        "Summarize task logs over a recent window, grouping counts by status and "
        "by error_type so an agent can triage a noisy task family. Restrict to a "
        "task name substring and/or a time window in hours; the working set is "
        "bounded by window_count (newest first)."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "task_name": {
                "type": "string",
                "description": "Substring match on task name.",
            },
            "window_hours": {
                "type": "number",
                "minimum": 0,
                "description": "Only include logs created within the last N hours.",
            },
            "window_count": {
                "type": "integer",
                "minimum": 1,
                "maximum": _MAX_LIST_LIMIT,
                "description": (
                    "Max recent logs to scan "
                    f"(default {_DEFAULT_SUMMARY_WINDOW_COUNT})."
                ),
            },
        },
        "additionalProperties": False,
    },
    annotations=READS_LOGS,
)
def summarize_task_log_failures(arguments: Dict[str, Any]) -> Dict[str, Any]:
    params = _build_filter_params({"task_name": arguments.get("task_name")})
    window_count = _clamp_limit(
        arguments.get("window_count"),
        default=_DEFAULT_SUMMARY_WINDOW_COUNT,
        maximum=_MAX_LIST_LIMIT,
    )
    window_hours = arguments.get("window_hours")

    with get_reusable_sync_transaction() as session:
        repo = TaskLogRepository(session=session)
        filters = []
        if window_hours is not None:
            cutoff = datetime.now(timezone.utc) - timedelta(hours=float(window_hours))
            filters.append(TaskLog.created_at >= cutoff)
        logs = repo.find(params=params, filters=filters, limit=window_count)

        by_status: Counter[str] = Counter()
        by_error_type: Counter[str] = Counter()
        for log in logs:
            by_status[log.status] += 1
            if log.error_type:
                by_error_type[log.error_type] += 1

        return {
            "task_name": arguments.get("task_name"),
            "window_hours": window_hours,
            "scanned": len(logs),
            "by_status": dict(by_status),
            "by_error_type": dict(by_error_type),
        }


@mcp_tool(
    name="list_task_health",
    description=(
        "Return one compact health rollup per API-enabled task and tracked "
        "scheduled task, joining task "
        "metadata with bounded recent TaskLog aggregates. Use this before "
        "drilling into flagged tasks with get_task_log."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "task_name": {
                "type": "string",
                "description": "Substring match on task name.",
            },
            "only_anomalies": {
                "type": "boolean",
                "description": "When true, return only tasks with anomaly flags.",
            },
            "window_hours": {
                "type": "number",
                "minimum": 0,
                "description": (
                    "Only scan logs created within the last N hours "
                    f"(default {DEFAULT_HEALTH_WINDOW_HOURS}); zero disables "
                    "the time cutoff."
                ),
            },
            "window_count": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_HEALTH_WINDOW_COUNT,
                "description": (
                    "Maximum recent logs to scan per task "
                    f"(default {DEFAULT_HEALTH_WINDOW_COUNT})."
                ),
            },
        },
        "additionalProperties": False,
    },
    annotations=READS_LOGS,
)
def list_task_health(arguments: Dict[str, Any]) -> Dict[str, Any]:
    return get_task_health_payload(
        task_name=arguments.get("task_name"),
        only_anomalies=bool(arguments.get("only_anomalies", False)),
        window_hours=arguments.get("window_hours", DEFAULT_HEALTH_WINDOW_HOURS),
        window_count=_clamp_limit(
            arguments.get("window_count"),
            default=DEFAULT_HEALTH_WINDOW_COUNT,
            maximum=MAX_HEALTH_WINDOW_COUNT,
        ),
    )
