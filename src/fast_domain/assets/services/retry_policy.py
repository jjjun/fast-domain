"""Shared retry policy helpers for failed asset maintenance tasks."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import or_
from sqlalchemy.orm.attributes import InstrumentedAttribute

from fast_domain.config import config as fast_domain_config


@dataclass(frozen=True)
class FailedRetryPolicy:
    retry_after_days: int
    max_retries: int
    force: bool = False


def build_failed_retry_policy(
    *,
    retry_after_days: int | None = None,
    max_retries: int | None = None,
    force: bool = False,
) -> FailedRetryPolicy:
    """Resolve failed retry parameters against asset config defaults."""
    resolved_retry_after_days = (
        fast_domain_config.assets.failed_retry_after_days
        if retry_after_days is None
        else retry_after_days
    )
    resolved_max_retries = (
        fast_domain_config.assets.failed_max_retries
        if max_retries is None
        else max_retries
    )
    if resolved_retry_after_days < 0:
        raise ValueError("retry_after_days must be greater than or equal to 0")
    if resolved_max_retries < 0:
        raise ValueError("max_retries must be greater than or equal to 0")
    return FailedRetryPolicy(
        retry_after_days=resolved_retry_after_days,
        max_retries=resolved_max_retries,
        force=force,
    )


def apply_failed_retry_filters(
    query,
    *,
    attempted_at_column,
    retry_count_column,
    disabled_at_column,
    policy: FailedRetryPolicy,
):
    """Apply shared failed retry filters unless force is enabled."""
    if policy.force:
        return query

    query = query.filter(disabled_at_column.is_(None))

    if policy.max_retries > 0:
        query = query.filter(retry_count_column < policy.max_retries)
    else:
        query = query.filter(retry_count_column < 0)

    if policy.retry_after_days > 0:
        cutoff = datetime.now(timezone.utc) - timedelta(days=policy.retry_after_days)
        query = query.filter(
            or_(
                attempted_at_column.is_(None),
                attempted_at_column <= cutoff,
            )
        )

    return query


def mark_retry_success(
    target: Any,
    *,
    attempted_at_column: InstrumentedAttribute[Any],
    retry_count_column: InstrumentedAttribute[Any],
) -> None:
    """Record a successful attempt and reset consecutive failed retry count."""
    setattr(target, attempted_at_column.key, datetime.now(timezone.utc))
    setattr(target, retry_count_column.key, 0)


def mark_retry_failure(
    target: Any,
    *,
    attempted_at_column: InstrumentedAttribute[Any],
    retry_count_column: InstrumentedAttribute[Any],
) -> None:
    """Record a failed attempt and increment consecutive failed retry count."""
    setattr(target, attempted_at_column.key, datetime.now(timezone.utc))
    current = getattr(target, retry_count_column.key, 0) or 0
    setattr(target, retry_count_column.key, current + 1)
