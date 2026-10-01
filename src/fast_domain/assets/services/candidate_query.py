from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Iterable

from sqlalchemy import select

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.services.retry_policy import (
    apply_failed_retry_filters,
    build_failed_retry_policy,
)


def apply_retryable_mode_filters(
    query,
    *,
    mode: str,
    status_column,
    new_status,
    failed_statuses,
    attempted_at_column,
    retry_count_column,
    disabled_at_column,
    retry_after_days: int | None = None,
    max_retries: int | None = None,
    force: bool = False,
    stale_status=None,
    stale_at_column=None,
    stale_after_hours: int | None = None,
    all_excluded_statuses: Iterable | None = None,
    valid_modes: set[str] | None = None,
):
    """Apply common new/failed/stale/all filters for retryable asset maintenance."""
    allowed_modes = valid_modes or {"new", "failed", "stale", "all"}
    if mode not in allowed_modes:
        choices = ", ".join(sorted(allowed_modes))
        raise ValueError(f"Invalid mode: {mode}. Must be one of: {choices}")

    if mode == "new":
        return query.filter(status_column == new_status)

    if mode == "failed":
        if isinstance(failed_statuses, (list, tuple, set, frozenset)):
            query = query.filter(status_column.in_(list(failed_statuses)))
        else:
            query = query.filter(status_column == failed_statuses)
        policy = build_failed_retry_policy(
            retry_after_days=retry_after_days,
            max_retries=max_retries,
            force=force,
        )
        return apply_failed_retry_filters(
            query,
            attempted_at_column=attempted_at_column,
            retry_count_column=retry_count_column,
            disabled_at_column=disabled_at_column,
            policy=policy,
        )

    if mode == "stale":
        if stale_at_column is None or stale_after_hours is None:
            raise ValueError("stale mode is not supported for this query")
        cutoff = datetime.now(timezone.utc) - timedelta(hours=stale_after_hours)
        query = query.filter(stale_at_column < cutoff)
        if stale_status is not None:
            query = query.filter(status_column == stale_status)
        return query

    if all_excluded_statuses:
        return query.filter(status_column.notin_(list(all_excluded_statuses)))
    return query


def find_soft_deleted_asset_ids(
    session,
    asset_ids: list[int],
    asset_type: AssetType,
) -> set[int]:
    """Return requested IDs belonging to soft-deleted assets of this type."""
    if not asset_ids:
        return set()

    result = session.execute(
        select(AssetItemModel.id).where(
            AssetItemModel.id.in_(asset_ids),
            AssetItemModel.type == asset_type,
            AssetItemModel.deleted_at.is_not(None),
        )
    )
    return set(result.scalars().all())
