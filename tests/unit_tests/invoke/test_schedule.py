from datetime import datetime, timezone
from random import Random

import pytest

from fast_domain.invoke.schedule import (
    floor_utc_window_start,
    format_window_key,
    generate_random_offsets,
    get_window_start_cron,
    parse_window_seconds,
)


def test_parse_window_seconds_supports_daily_and_hour_windows():
    assert parse_window_seconds("1d") == 86400
    assert parse_window_seconds("12h") == 43200


@pytest.mark.parametrize("window", ["", "daily", "0h", "2d", "5h"])
def test_parse_window_seconds_rejects_unsupported_forms(window):
    with pytest.raises(ValueError):
        parse_window_seconds(window)


def test_get_window_start_cron_returns_utc_window_starts():
    assert get_window_start_cron("1d") == (0, 0)
    assert get_window_start_cron("12h") == ({0, 12}, 0)


def test_floor_utc_window_start_and_key_are_timezone_aware():
    start = floor_utc_window_start(
        datetime(2026, 6, 25, 15, 30, 0, tzinfo=timezone.utc),
        12 * 60 * 60,
    )

    assert start == datetime(2026, 6, 25, 12, 0, 0, tzinfo=timezone.utc)
    assert format_window_key(start) == "20260625T120000Z"


def test_generate_random_offsets_is_seedable_and_within_window():
    offsets = generate_random_offsets(3, 100, rng=Random(1))

    assert offsets == sorted(offsets)
    assert len(offsets) == 3
    assert all(0 <= offset < 100 for offset in offsets)
    assert offsets == generate_random_offsets(3, 100, rng=Random(1))
