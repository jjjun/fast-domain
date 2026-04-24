"""Balanced fetch utility for scheduled tasks."""

from __future__ import annotations

from typing import Callable, TypeVar

T = TypeVar("T")


def fetch_balanced(
    new_fn: Callable[[int], list[T]],
    stale_fn: Callable[[int], list[T]],
    limit: int,
) -> list[T]:
    """Fetch items balancing new and stale candidates.

    Allocates half of *limit* to new (unprocessed) items via *new_fn*, then
    fills the remaining slots with stale items via *stale_fn*.  When new items
    are fewer than the allocated half, the leftover quota is given to stale.
    When stale items are absent the full limit is consumed by new items.

    Args:
        new_fn: Callable that accepts a limit integer and returns new items.
        stale_fn: Callable that accepts a limit integer and returns stale items.
        limit: Total number of items to return.  Must be a positive integer.

    Returns:
        A list containing new items followed by stale items, up to *limit* total.

    Raises:
        ValueError: If *limit* is not a positive integer.
    """
    if not isinstance(limit, int) or limit <= 0:
        raise ValueError(f"limit must be a positive integer, got {limit!r}")

    half = limit // 2
    new_quota = half if half > 0 else 1
    new_items = new_fn(new_quota)

    remaining = limit - len(new_items)
    if remaining <= 0:
        return new_items

    stale_items = stale_fn(remaining)
    return new_items + stale_items
