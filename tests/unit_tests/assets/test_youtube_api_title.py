import pytest

from fast_domain.assets.strategies.youtube_strategy import YoutubeStrategy


def test_extract_video_id():
    strategy = YoutubeStrategy()

    assert strategy.extract_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert strategy.extract_video_id("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert (
        strategy.extract_video_id("https://youtu.be/Tvx-jhw2WJY?si=YF0_QCp59raNv_5b")
        == "Tvx-jhw2WJY"
    )
    assert strategy.extract_video_id("https://www.youtube.com/embed/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert strategy.extract_video_id("https://www.youtube.com/v/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert strategy.extract_video_id("https://example.com") is None


def test_is_valid_video_id():
    assert YoutubeStrategy.is_valid_video_id("dQw4w9WgXcQ") is True
    assert YoutubeStrategy.is_valid_video_id("too-short") is False


@pytest.mark.asyncio
async def test_fetch_metadata_without_api_key():
    strategy = YoutubeStrategy(api_key=None)

    metadata = await strategy.fetch_metadata_async(
        youtube_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    )

    assert metadata is not None
    assert metadata["video_id"] == "dQw4w9WgXcQ"
    assert metadata["youtube_url"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert "thumbnail_url" in metadata
    assert metadata["title"] == ""


@pytest.mark.asyncio
async def test_fetch_metadata_canonicalizes_short_url_without_api_key():
    strategy = YoutubeStrategy(api_key=None)

    metadata = await strategy.fetch_metadata_async(
        youtube_url="https://youtu.be/Tvx-jhw2WJY?si=YF0_QCp59raNv_5b"
    )

    assert metadata is not None
    assert metadata["video_id"] == "Tvx-jhw2WJY"
    assert metadata["youtube_url"] == "https://www.youtube.com/watch?v=Tvx-jhw2WJY"
