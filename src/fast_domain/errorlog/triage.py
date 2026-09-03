"""Projection-only, grouped ErrorLog triage summaries.

Unlike ``summarize_errors`` in ``fast_domain.ai.tools.error_logs``, which loads
whole ``ErrorLog`` rows through ``ErrorLogRepository.find()`` (including
``message`` and ``traceback``) and discards the text afterward, this module
selects only structured columns, so untrusted log text never enters the
process.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from repom.database import get_reusable_sync_transaction
from sqlalchemy import select
from sqlalchemy.orm import Session

from fast_domain.agent_safe import text_value_profile
from fast_domain.errorlog.models import ErrorLog
from fast_domain.errorlog.views import route_template_from_context

_DEFAULT_ID_LIMIT = 5


def summarize_error_log_groups(
    *,
    window_hours: float,
    session: Session | None = None,
    id_limit: int = _DEFAULT_ID_LIMIT,
) -> dict[str, Any]:
    """Group recent ErrorLogs by a composite key without loading log text.

    Groups on ``(source, kind, error_type, logger_name, status_code,
    route_template)``. Each group carries the composite key, a ``count``, up
    to ``id_limit`` representative ``ids``, and an aggregated
    ``context_profile`` over the group's ``context_json`` values.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(hours=float(window_hours))
    if session is not None:
        rows = _fetch_triage_rows(session, occurred_at_from=cutoff)
    else:
        with get_reusable_sync_transaction() as owned_session:
            rows = _fetch_triage_rows(owned_session, occurred_at_from=cutoff)

    groups: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in rows:
        route_template = route_template_from_context(row.context_json)
        key = (
            row.source,
            row.kind,
            row.error_type,
            row.logger_name,
            row.status_code,
            route_template,
        )
        group = groups.setdefault(
            key,
            {
                "source": row.source,
                "kind": row.kind,
                "error_type": row.error_type,
                "logger_name": row.logger_name,
                "status_code": row.status_code,
                "route_template": route_template,
                "count": 0,
                "ids": [],
                "context_profile": _empty_profile(),
            },
        )
        group["count"] += 1
        if len(group["ids"]) < id_limit:
            group["ids"].append(row.id)
        _add_profile(group["context_profile"], text_value_profile(row.context_json))

    return {"window_hours": window_hours, "groups": list(groups.values())}


def _fetch_triage_rows(session: Session, *, occurred_at_from: datetime):
    """Select only structured ErrorLog columns; message and traceback are never loaded."""
    stmt = (
        select(
            ErrorLog.id,
            ErrorLog.source,
            ErrorLog.kind,
            ErrorLog.error_type,
            ErrorLog.logger_name,
            ErrorLog.status_code,
            ErrorLog.context_json,
        )
        .where(ErrorLog.occurred_at >= occurred_at_from)
        .order_by(ErrorLog.id.desc())
    )
    return list(session.execute(stmt))


def _empty_profile() -> dict[str, int]:
    return {"length": 0, "ascii_printable": 0, "newline": 0, "c0_control": 0, "non_ascii": 0}


def _add_profile(total: dict[str, int], profile: dict[str, int]) -> None:
    for key, value in profile.items():
        total[key] += value
