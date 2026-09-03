"""Agent-safe presentation views over ErrorLog rows.

These are importable directly so other transports (invoke tasks, REST routes,
cron reports) can reuse the same agent-safe error-log views that back the
built-in MCP tools in ``fast_domain.ai.tools.error_logs`` without going
through MCP.
"""

from __future__ import annotations

import json
from typing import Any

from fast_domain.agent_safe import (
    quarantine,
    text_profile,
    text_value_profile,
    traceback_frames,
)
from fast_domain.errorlog.models import ErrorLog


def route_template_from_context(context_json: object) -> str | None:
    """Return the trusted route template stored in an error context, if any."""
    if isinstance(context_json, dict):
        route = context_json.get("route")
        if isinstance(route, str):
            return route
    return None


def safe_error_log_view(log: ErrorLog) -> dict[str, Any]:
    """Return an agent-safe view of an ErrorLog: profiles, not raw text."""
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
        "route_template": route_template_from_context(item.get("context_json")),
        "message_profile": text_profile(item["message"]),
        "traceback_profile": text_profile(traceback),
        "context_json_profile": text_value_profile(item.get("context_json")),
        "traceback_frames": traceback_frames(traceback),
    }


def raw_error_log_view(log: ErrorLog) -> dict[str, str]:
    """Return the quarantined raw message, traceback, and context for a log."""
    item = log.to_dict()
    return {
        "message": quarantine(item["message"]),
        "traceback": quarantine(item.get("traceback") or ""),
        "context_json": quarantine(json.dumps(item.get("context_json"), default=str)),
    }
