from __future__ import annotations

import pytest

from fast_domain.assets.strategies.youtube_strategy import YoutubeStrategy
from fast_domain.ytdlp.video_id import (
    canonical_youtube_url,
    extract_video_id,
    is_valid_video_id,
)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "dQw4w9WgXcQ"),
        ("https://m.youtube.com/watch?v=dQw4w9WgXcQ&t=10", "dQw4w9WgXcQ"),
        ("https://youtu.be/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
        ("https://youtu.be/Tvx-jhw2WJY?si=YF0_QCp59raNv_5b", "Tvx-jhw2WJY"),
        ("https://www.youtube.com/embed/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
        ("https://www.youtube.com/v/dQw4w9WgXcQ/", "dQw4w9WgXcQ"),
        ("  https://youtu.be/dQw4w9WgXcQ  ", "dQw4w9WgXcQ"),
        ("https://www.youtube.com/watch?v=too-short", None),
        ("https://www.youtube.com/playlist?list=PL123", None),
        ("https://example.com/watch?v=dQw4w9WgXcQ", None),
        ("https://notyoutube.com/watch?v=dQw4w9WgXcQ", None),
        ("", None),
    ],
)
def test_extract_video_id(url, expected):
    assert extract_video_id(url) == expected


@pytest.mark.parametrize(
    ("video_id", "expected"),
    [
        ("dQw4w9WgXcQ", True),
        ("abc-_123XYZ", True),
        ("too-short", False),
        ("dQw4w9WgXcQx", False),
        ("dQw4w9WgXc!", False),
        ("", False),
        (None, False),
    ],
)
def test_is_valid_video_id(video_id, expected):
    assert is_valid_video_id(video_id) is expected


def test_canonical_youtube_url():
    assert (
        canonical_youtube_url("dQw4w9WgXcQ")
        == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    )


def test_youtube_strategy_delegates_to_the_ytdlp_helpers():
    assert YoutubeStrategy.extract_video_id(
        "https://youtu.be/dQw4w9WgXcQ"
    ) == extract_video_id("https://youtu.be/dQw4w9WgXcQ")
    assert YoutubeStrategy.is_valid_video_id("dQw4w9WgXcQ") is True
    assert YoutubeStrategy.is_valid_video_id("short") is False
    assert YoutubeStrategy.canonical_youtube_url(
        "dQw4w9WgXcQ"
    ) == canonical_youtube_url("dQw4w9WgXcQ")
