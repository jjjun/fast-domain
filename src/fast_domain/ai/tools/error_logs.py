"""Built-in read-only MCP tools for structured API and internal errors."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from repom.database import get_reusable_sync_transaction

from fast_domain.ai.registry import mcp_tool
from fast_domain.errorlog.models import ErrorLog
from fast_domain.errorlog.repository import ErrorLogFilterParams, ErrorLogRepository

_DEFAULT_LIMIT = 50
_MAX_LIMIT = 500
_DEFAULT_MESSAGE_MAX_CHARS = 1000
_MAX_MESSAGE_MAX_CHARS = 10000


def _limit(value: Any, default: int = _DEFAULT_LIMIT) -> int:
    try:
        return min(max(int(value), 1), _MAX_LIMIT)
    except (TypeError, ValueError):
        return default


def _params(arguments: dict[str, Any]) -> ErrorLogFilterParams:
    cutoff = None
    if arguments.get("window_hours") is not None:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=float(arguments["window_hours"]))
    return ErrorLogFilterParams(source=arguments.get("source"), kind=arguments.get("kind"), min_status_code=arguments.get("min_status_code"), max_status_code=arguments.get("max_status_code"), created_at_from=cutoff)


def _preview(log: ErrorLog, max_chars: int) -> dict[str, Any]:
    item = log.to_dict()
    if len(item["message"]) > max_chars:
        item["message_original_chars"] = len(item["message"])
        item["message_truncated"] = True
        item["message"] = item["message"][:max_chars]
    return item


@mcp_tool(name="list_error_logs", description="List recent structured request and internal error logs, newest first.", input_schema={"type": "object", "properties": {"source": {"type": "string", "enum": ["request", "internal"]}, "kind": {"type": "string"}, "min_status_code": {"type": "integer", "minimum": 100, "maximum": 599}, "max_status_code": {"type": "integer", "minimum": 100, "maximum": 599}, "window_hours": {"type": "number", "minimum": 0}, "limit": {"type": "integer", "minimum": 1, "maximum": _MAX_LIMIT}, "offset": {"type": "integer", "minimum": 0}, "message_max_chars": {"type": "integer", "minimum": 0, "maximum": _MAX_MESSAGE_MAX_CHARS}, "include_count": {"type": "boolean"}}, "additionalProperties": False})
def list_error_logs(arguments: dict[str, Any]) -> dict[str, Any]:
    max_chars = min(max(int(arguments.get("message_max_chars", _DEFAULT_MESSAGE_MAX_CHARS)), 0), _MAX_MESSAGE_MAX_CHARS)
    offset = max(int(arguments.get("offset", 0)), 0)
    params = _params(arguments)
    with get_reusable_sync_transaction() as session:
        repo = ErrorLogRepository(session)
        result = {"items": [_preview(item, max_chars) for item in repo.find(params=params, limit=_limit(arguments.get("limit")), offset=offset)], "limit": _limit(arguments.get("limit")), "offset": offset, "message_max_chars": max_chars}
        if arguments.get("include_count", True):
            result["total"] = repo.count_by_params(params)
        return result


@mcp_tool(name="get_error_log", description="Fetch one error log, including its sanitized traceback and context.", input_schema={"type": "object", "properties": {"log_id": {"type": "integer"}}, "required": ["log_id"], "additionalProperties": False})
def get_error_log(arguments: dict[str, Any]) -> dict[str, Any]:
    log_id = int(arguments["log_id"])
    with get_reusable_sync_transaction() as session:
        item = ErrorLogRepository(session).get_by_id(log_id)
        return {"found": item is not None, "log_id": log_id, "item": item.to_dict() if item else None}


@mcp_tool(name="summarize_errors", description="Summarize a bounded recent set of errors by source, kind, status code, and error type.", input_schema={"type": "object", "properties": {"source": {"type": "string", "enum": ["request", "internal"]}, "kind": {"type": "string"}, "window_hours": {"type": "number", "minimum": 0}, "window_count": {"type": "integer", "minimum": 1, "maximum": _MAX_LIMIT}}, "additionalProperties": False})
def summarize_errors(arguments: dict[str, Any]) -> dict[str, Any]:
    with get_reusable_sync_transaction() as session:
        logs = ErrorLogRepository(session).find(params=_params(arguments), limit=_limit(arguments.get("window_count")))
    return {"scanned": len(logs), "source": arguments.get("source"), "kind": arguments.get("kind"), "by_source": dict(Counter(item.source for item in logs)), "by_kind": dict(Counter(item.kind for item in logs)), "by_status_code": dict(Counter(item.status_code for item in logs if item.status_code is not None)), "by_error_type": dict(Counter(item.error_type for item in logs))}
