"""Invoke task implementations for asset retry maintenance."""

from repom.database import get_reusable_sync_transaction

from fast_domain.assets.services.retry_maintenance_service import (
    AssetRetryMaintenanceService,
)
from fast_domain.assets.services.retryable_kinds import (
    RetryableKind,
    resolve_retryable_kind,
)
from fast_domain.invoke.diagnostics import TaskSummary


def _parse_retryable_kinds(kind: str | None) -> tuple[RetryableKind, ...] | None:
    if kind is None or not kind.strip():
        return None
    values = [value.strip() for value in kind.split(",") if value.strip()]
    if not values:
        return None
    return tuple(dict.fromkeys(resolve_retryable_kind(value) for value in values))


def retry_backlog(c, kind: str = None) -> dict:
    """Summarize retrying, exhausted, and abandoned asset maintenance rows."""
    kinds = _parse_retryable_kinds(kind)
    with get_reusable_sync_transaction() as session:
        backlog = AssetRetryMaintenanceService(session).get_backlog(kinds)

    summary = TaskSummary("assets.retry-backlog")
    for retryable_kind, counts in backlog.items():
        summary.add_count(f"{retryable_kind.value}.retrying", counts.retrying)
        summary.add_count(f"{retryable_kind.value}.exhausted", counts.exhausted)
        summary.add_count(f"{retryable_kind.value}.abandoned", counts.abandoned)
    if kind:
        summary.add_detail(f"kind={kind}")
    return summary.emit()


def abandon_exhausted(
    c,
    kind: str = None,
    reason: str = "retry_exhausted",
    execute: bool = False,
) -> dict:
    """Dry-run or disable exhausted asset maintenance retry rows."""
    kinds = _parse_retryable_kinds(kind)
    with get_reusable_sync_transaction() as session:
        results = AssetRetryMaintenanceService(session).abandon_exhausted(
            kinds,
            reason=reason,
            execute=execute,
        )

    summary = TaskSummary("assets.abandon-exhausted")
    for retryable_kind, counts in results.items():
        summary.add_count(f"{retryable_kind.value}.matched", counts.matched)
        summary.add_count(
            f"{retryable_kind.value}.abandoned",
            counts.changed,
        )
        if not execute:
            summary.add_count(
                f"{retryable_kind.value}.would_abandon",
                counts.matched,
            )
    summary.add_detail(f"execute={execute} reason={reason}")
    return summary.emit()


def reinstate_abandoned(
    c,
    kind: str = None,
    include_permanent: bool = False,
    execute: bool = False,
) -> dict:
    """Dry-run or reinstate abandoned retries, including permanent rows on request."""
    kinds = _parse_retryable_kinds(kind)
    with get_reusable_sync_transaction() as session:
        results = AssetRetryMaintenanceService(session).reinstate_abandoned(
            kinds,
            include_permanent=include_permanent,
            execute=execute,
        )

    summary = TaskSummary("assets.reinstate-abandoned")
    for retryable_kind, counts in results.items():
        summary.add_count(f"{retryable_kind.value}.matched", counts.matched)
        summary.add_count(
            f"{retryable_kind.value}.reinstated",
            counts.changed,
        )
        if not execute:
            summary.add_count(
                f"{retryable_kind.value}.would_reinstate",
                counts.matched,
            )
    summary.add_detail(
        f"execute={execute} include_permanent={include_permanent}"
    )
    return summary.emit()
