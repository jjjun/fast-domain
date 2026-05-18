"""Generic lifecycle helpers for project-owned image asset link rows."""

from __future__ import annotations

from datetime import datetime
from typing import Any

CURRENT_SOURCE_SCORE_BONUS = 1.0
PREFERRED_SCORE_BONUS = 10000.0


def asset_quality_score(asset: Any) -> float:
    image = getattr(asset, "image", None)
    width = int(getattr(image, "width", 0) or 0)
    height = int(getattr(image, "height", 0) or 0)
    return (width * height) / 100000.0


def score_asset_link(
    *,
    asset: Any,
    is_current_source: bool,
    is_preferred: bool = False,
) -> float:
    score = asset_quality_score(asset)
    if is_current_source:
        score += CURRENT_SOURCE_SCORE_BONUS
    if is_preferred:
        score += PREFERRED_SCORE_BONUS
    return score


def has_active_asset(link: Any) -> bool:
    asset = getattr(link, "asset_item", None)
    return asset is not None and not is_deleted(asset)


def mark_link_seen(
    link: Any,
    *,
    asset: Any,
    now: datetime,
    display_order: int | None = None,
) -> None:
    if is_deleted(link):
        _restore(link)
    if display_order is not None:
        link.display_order = display_order
    if getattr(link, "first_seen_at", None) is None:
        link.first_seen_at = now
    link.last_seen_at = now
    link.last_missing_at = None
    link.is_current_source = True
    link.selection_score = score_asset_link(
        asset=asset,
        is_current_source=True,
        is_preferred=bool(getattr(link, "is_preferred", False)),
    )


def mark_link_missing(link: Any, *, now: datetime) -> bool:
    changed = False
    asset = getattr(link, "asset_item", None)
    if is_deleted(link) and asset is not None and not is_deleted(asset):
        _restore(link)
        changed = True
    if getattr(link, "is_current_source", False):
        changed = True
    link.is_current_source = False
    link.last_missing_at = now
    if asset is not None:
        link.selection_score = score_asset_link(
            asset=asset,
            is_current_source=False,
            is_preferred=bool(getattr(link, "is_preferred", False)),
        )
    return changed


def is_deleted(row: Any) -> bool:
    if hasattr(row, "is_deleted"):
        return bool(getattr(row, "is_deleted"))
    return getattr(row, "deleted_at", None) is not None


def not_deleted_filter(model: type[Any]) -> Any:
    deleted_at = getattr(model, "deleted_at", None)
    if deleted_at is not None:
        return deleted_at.is_(None)

    is_deleted = getattr(model, "is_deleted", None)
    if is_deleted is not None:
        return is_deleted.is_(False)

    raise AttributeError(
        f"{model.__name__} must define deleted_at or is_deleted for asset link helpers"
    )


def _restore(row: Any) -> None:
    restore = getattr(row, "restore", None)
    if callable(restore):
        restore()
        return
    if hasattr(row, "is_deleted"):
        row.is_deleted = False
    if hasattr(row, "deleted_at"):
        row.deleted_at = None
