"""Built-in read-only MCP tools for structured API and internal errors."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from repom.database import get_reusable_sync_transaction

from fast_domain.agent_safe import (
    quarantine,
    text_profile,
    text_value_profile,
    traceback_frames,
)
from fast_domain.ai.registry import mcp_tool
from fast_domain.errorlog.models import ErrorLog
from fast_domain.errorlog.repository import ErrorLogFilterParams, ErrorLogRepository

_DEFAULT_LIMIT = 50
_MAX_LIMIT = 500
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
    return ErrorLogFilterParams(
        source=arguments.get("source"),
        kind=arguments.get("kind"),
        min_status_code=arguments.get("min_status_code"),
        max_status_code=arguments.get("max_status_code"),
        created_at_from=cutoff,
    )


def _route_template(context_json: object) -> str | None:
    if isinstance(context_json, dict):
        route = context_json.get("route")
        if isinstance(route, str):
            return route
    return None


def _safe_log(log: ErrorLog) -> dict[str, Any]:
    item = log.to_dict()
    traceback = item.get("traceback") or ""
    return {
        "id": item["id"],
        "source": item["source"],
        "kind": item["kind"],
        "method": item["method"],
        "status_code": item["status_code"],
        "error_type": item["error_type"],
        "request_id": item["request_id"],
        "logger_name": item["logger_name"],
        "occurred_at": item["occurred_at"],
        "created_at": item["created_at"],
        "route_template": _route_template(item.get("context_json")),
        "message_profile": text_profile(item["message"]),
        "traceback_profile": text_profile(traceback),
        "context_json_profile": text_value_profile(item.get("context_json")),
        "traceback_frames": traceback_frames(traceback),
    }


def _raw_log(log: ErrorLog) -> dict[str, str]:
    item = log.to_dict()
    return {
        "message": quarantine(item["message"]),
        "traceback": quarantine(item.get("traceback") or ""),
        "context_json": quarantine(json.dumps(item.get("context_json"), default=str)),
    }


@mcp_tool(
    name="list_error_logs",
    description="List recent structured errors without returning untrusted log text.",
    input_schema={
        "type": "object",
        "properties": {
            "source": {"type": "string", "enum": ["request", "internal"]},
            "kind": {"type": "string"},
            "min_status_code": {"type": "integer", "minimum": 100, "maximum": 599},
            "max_status_code": {"type": "integer", "minimum": 100, "maximum": 599},
            "window_hours": {"type": "number", "minimum": 0},
            "limit": {"type": "integer", "minimum": 1, "maximum": _MAX_LIMIT},
            "offset": {"type": "integer", "minimum": 0},
            "message_max_chars": {
                "type": "integer",
                "minimum": 0,
                "maximum": _MAX_MESSAGE_MAX_CHARS,
                "description": "Accepted for compatibility; text is not returned by this tool.",
            },
            "include_count": {"type": "boolean"},
        },
        "additionalProperties": False,
    },
)
def list_error_logs(arguments: dict[str, Any]) -> dict[str, Any]:
    offset = max(int(arguments.get("offset", 0)), 0)
    params = _params(arguments)
    with get_reusable_sync_transaction() as session:
        repo = ErrorLogRepository(session)
        result = {
            "items": [
                _safe_log(item)
                for item in repo.find(params=params, limit=_limit(arguments.get("limit")), offset=offset)
            ],
            "limit": _limit(arguments.get("limit")),
            "offset": offset,
        }
        if arguments.get("include_count", True):
            result["total"] = repo.count_by_params(params)
        return result


@mcp_tool(
    name="get_error_log",
    description=(
        "Fetch one error log without untrusted log text. Pass include_raw=true "
        "to receive quarantined raw message, traceback, and context data."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "log_id": {"type": "integer"},
            "include_raw": {"type": "boolean"},
        },
        "required": ["log_id"],
        "additionalProperties": False,
    },
)
def get_error_log(arguments: dict[str, Any]) -> dict[str, Any]:
    log_id = int(arguments["log_id"])
    with get_reusable_sync_transaction() as session:
        item = ErrorLogRepository(session).get_by_id(log_id)
        if item is None:
            return {"found": False, "log_id": log_id, "item": None}
        result = {"found": True, "log_id": log_id, "item": _safe_log(item)}
        if arguments.get("include_raw", False):
            result["raw"] = _raw_log(item)
        return result


@mcp_tool(
    name="summarize_errors",
    description="Summarize a bounded recent set of errors by trusted fields.",
    input_schema={
        "type": "object",
        "properties": {
            "source": {"type": "string", "enum": ["request", "internal"]},
            "kind": {"type": "string"},
            "window_hours": {"type": "number", "minimum": 0},
            "window_count": {"type": "integer", "minimum": 1, "maximum": _MAX_LIMIT},
        },
        "additionalProperties": False,
    },
)
def summarize_errors(arguments: dict[str, Any]) -> dict[str, Any]:
    with get_reusable_sync_transaction() as session:
        logs = ErrorLogRepository(session).find(
            params=_params(arguments), limit=_limit(arguments.get("window_count"))
        )
        route_templates = [
            route_template
            for item in logs
            if (route_template := _route_template(item.context_json)) is not None
        ]
        return {
            "scanned": len(logs),
            "source": arguments.get("source"),
            "kind": arguments.get("kind"),
            "by_source": dict(Counter(item.source for item in logs)),
            "by_kind": dict(Counter(item.kind for item in logs)),
            "by_status_code": dict(
                Counter(item.status_code for item in logs if item.status_code is not None)
            ),
            "by_error_type": dict(Counter(item.error_type for item in logs)),
            "by_route_template": dict(Counter(route_templates)),
        }
