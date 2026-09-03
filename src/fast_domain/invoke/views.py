"""Agent-safe presentation views over TaskLog rows.

These are importable directly so other transports (invoke tasks, REST routes,
cron reports) can reuse the same agent-safe task-log views that back the
built-in MCP tools in ``fast_domain.ai.tools.task_logs`` without going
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
from fast_domain.invoke.models import TaskLog


def traceback_from_option_json(option_json: object) -> str:
    """Return the traceback text stored in a TaskLog's option_json, if any."""
    if isinstance(option_json, dict):
        traceback = option_json.get("traceback")
        if isinstance(traceback, str):
            return traceback
    return ""


def safe_task_log_view(log: TaskLog) -> dict[str, Any]:
    """Return an agent-safe view of a TaskLog: profiles, not raw text."""
    item = log.to_dict()
    traceback = traceback_from_option_json(item.get("option_json"))
    return {
        "id": item["id"],
        "task_name": item["task_name"],
        "status": item["status"],
        "error_type": item["error_type"],
        "pid": item["pid"],
        "arq_job_id": item["arq_job_id"],
        "started_at": item["started_at"],
        "finished_at": item["finished_at"],
        "created_at": item["created_at"],
        "has_error": item["has_error"],
        "message_profile": text_profile(item["message"]),
        "option_json_profile": text_value_profile(item.get("option_json")),
        "traceback_profile": text_profile(traceback),
        "traceback_frames": traceback_frames(traceback),
    }


def raw_task_log_view(log: TaskLog) -> dict[str, Any]:
    """Return the quarantined raw message, option data, and traceback for a log."""
    item = log.to_dict()
    traceback = traceback_from_option_json(item.get("option_json"))
    return {
        "message": quarantine(item["message"]),
        "option_json": quarantine(json.dumps(item.get("option_json"), default=str)),
        "traceback": quarantine(traceback),
    }
