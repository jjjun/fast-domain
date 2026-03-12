import pytest

from fast_domain.assets.strategies.youtube_strategy import YoutubeStrategy


def test_extract_video_id():
    strategy = YoutubeStrategy()

    assert strategy._extract_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert strategy._extract_video_id("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert strategy._extract_video_id("https://www.youtube.com/embed/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert strategy._extract_video_id("https://example.com") is None


def test_fetch_metadata_without_api_key():
    strategy = YoutubeStrategy(api_key=None)

    metadata = strategy.fetch_metadata(youtube_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ")

    assert metadata is not None
    assert metadata["video_id"] == "dQw4w9WgXcQ"
    assert metadata["youtube_url"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert "thumbnail_url" in metadata
    assert metadata["title"] == ""


@pytest.mark.skip(reason="Requires a real YouTube API key and network access")
def test_fetch_metadata_with_api_key():
    from fast_domain.config import config

    if not config.assets.youtube_api_key:
        pytest.skip("YouTube API key not configured")

    strategy = YoutubeStrategy(api_key=config.assets.youtube_api_key)
    metadata = strategy.fetch_metadata(youtube_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ")

    assert metadata is not None
    assert metadata["video_id"] == "dQw4w9WgXcQ"
    assert metadata["title"] != ""
    assert metadata["channel_name"] != ""
    assert metadata["duration_ms"] > 0
