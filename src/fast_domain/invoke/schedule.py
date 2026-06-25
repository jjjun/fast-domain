"""Scheduling helpers for invoke task metadata."""

from __future__ import annotations

import random
import re
from datetime import datetime, timedelta, timezone
from typing import Protocol

_WINDOW_RE = re.compile(r"^(?P<count>[1-9]\d*)(?P<unit>[dh])$")


class RandomRange(Protocol):
    def randrange(self, stop: int) -> int: ...


def parse_window_seconds(window: str) -> int:
    """Parse supported arq_random window strings into seconds.

    Supported MVP forms are ``"1d"`` and hour windows that divide a UTC day,
    such as ``"12h"``, ``"6h"``, and ``"1h"``.
    """
    if not isinstance(window, str):
        raise TypeError("window must be a string")

    match = _WINDOW_RE.match(window)
    if match is None:
        raise ValueError("window must use '<positive integer><h|d>'")

    count = int(match.group("count"))
    unit = match.group("unit")

    if unit == "d":
        if count != 1:
            raise ValueError("only 1d day windows are supported")
        return 24 * 60 * 60

    if 24 % count != 0:
        raise ValueError("hour windows must divide 24h evenly")
    return count * 60 * 60


def get_window_start_cron(window: str) -> tuple[int | set[int], int]:
    """Return the UTC cron hour/minute for the start of each window."""
    window_seconds = parse_window_seconds(window)
    if window_seconds == 24 * 60 * 60:
        return 0, 0

    window_hours = window_seconds // (60 * 60)
    return set(range(0, 24, window_hours)), 0


def floor_utc_window_start(now: datetime, window_seconds: int) -> datetime:
    """Return the UTC start timestamp for the window containing ``now``."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    utc_now = now.astimezone(timezone.utc).replace(microsecond=0)
    day_start = utc_now.replace(hour=0, minute=0, second=0)
    if window_seconds >= 24 * 60 * 60:
        return day_start

    elapsed_seconds = int((utc_now - day_start).total_seconds())
    bucket_start = (elapsed_seconds // window_seconds) * window_seconds
    return day_start + timedelta(seconds=bucket_start)


def format_window_key(window_start: datetime) -> str:
    """Format a UTC window start for idempotent arq job ids."""
    if window_start.tzinfo is None or window_start.utcoffset() is None:
        raise ValueError("window_start must be timezone-aware")
    return window_start.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def generate_random_offsets(
    runs: int,
    window_seconds: int,
    *,
    rng: RandomRange | None = None,
) -> list[int]:
    """Generate sorted random offsets in ``[0, window_seconds)``."""
    if runs <= 0:
        raise ValueError("runs must be positive")
    if window_seconds <= 0:
        raise ValueError("window_seconds must be positive")

    resolved_rng = rng or random.SystemRandom()
    return sorted(resolved_rng.randrange(window_seconds) for _ in range(runs))
