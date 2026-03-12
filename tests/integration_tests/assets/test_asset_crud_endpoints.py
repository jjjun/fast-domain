from __future__ import annotations

import io
import json
from unittest.mock import AsyncMock

import pytest

from fast_domain.assets.repositories.asset_item import AssetItemRepository
from fast_domain.assets.repositories.asset_item_audio import AssetItemAudioRepository
from fast_domain.assets.repositories.asset_item_video import AssetItemVideoRepository
from fast_domain.assets.repositories.asset_item_youtube import AssetItemYoutubeRepository
from fast_domain.assets.strategies.youtube_strategy import YoutubeStrategy


@pytest.mark.asyncio
async def test_create_audio_asset_upload(
    assets_api_client,
    configure_upload_dirs,
    async_db_test,
) -> None:
    audio_bytes = b"fake audio data"
    files = {
        "file": ("sample.mp3", io.BytesIO(audio_bytes), "audio/mpeg"),
    }
    data = {
        "title": "Sample Audio",
        "duration_ms": "1234",
        "note": "Sample note",
        "meta": json.dumps({"language": "ja"}),
    }

    response = assets_api_client.post("/assets/audios", files=files, data=data)
    assert response.status_code == 200

    item = response.json()["item"]
    assert item["title"] == "Sample Audio"
    assert item["type"] == "audio"
    assert item["size_bytes"] == len(audio_bytes)
    assert item["duration_ms"] == 1234

    repo = AssetItemRepository(session=async_db_test)
    stored_item = await repo.get_by_title("Sample Audio")
    assert stored_item is not None

    audio_repo = AssetItemAudioRepository(session=async_db_test)
    stored_audio_records = await audio_repo.get_by("asset_item_id", stored_item.id)
    assert stored_audio_records
    assert stored_audio_records[0].duration_ms == 1234


@pytest.mark.asyncio
async def test_create_video_asset_upload(
    assets_api_client,
    configure_upload_dirs,
    async_db_test,
) -> None:
    video_bytes = b"fake video data"
    files = {
        "file": ("sample.mp4", io.BytesIO(video_bytes), "video/mp4"),
    }
    data = {
        "title": "Sample Video",
        "width": "1920",
        "height": "1080",
        "fps": "30",
        "duration_ms": "5432",
        "codec": "h264",
        "note": "Sample note",
        "meta": json.dumps({"language": "ja"}),
    }

    response = assets_api_client.post("/assets/videos", files=files, data=data)
    assert response.status_code == 200

    item = response.json()["item"]
    assert item["title"] == "Sample Video"
    assert item["type"] == "video"
    assert item["size_bytes"] == len(video_bytes)
    assert item["width"] == 1920
    assert item["height"] == 1080
    assert item["fps"] == 30
    assert item["duration_ms"] == 5432
    assert item["codec"] == "h264"

    repo = AssetItemRepository(session=async_db_test)
    stored_item = await repo.get_by_title("Sample Video")
    assert stored_item is not None

    video_repo = AssetItemVideoRepository(session=async_db_test)
    stored_video_records = await video_repo.get_by("asset_item_id", stored_item.id)
    assert stored_video_records
    assert stored_video_records[0].width == 1920
    assert stored_video_records[0].height == 1080
    assert stored_video_records[0].fps == 30
    assert stored_video_records[0].duration_ms == 5432
    assert stored_video_records[0].codec == "h264"


def test_create_video_asset_rejects_non_mp4(
    assets_api_client,
    configure_upload_dirs,
) -> None:
    files = {
        "file": ("sample.webm", io.BytesIO(b"fake"), "video/webm"),
    }
    data = {
        "title": "Non-MP4 Video Test",
    }

    response = assets_api_client.post("/assets/videos", files=files, data=data)
    assert response.status_code == 400
    assert response.json()["detail"] == "Only mp4 video files are supported"


@pytest.mark.asyncio
async def test_create_youtube_asset(
    assets_api_client,
    monkeypatch: pytest.MonkeyPatch,
    async_db_test,
) -> None:
    mock_metadata = {
        "video_id": "dQw4w9WgXcQ",
        "youtube_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "channel_name": "Test Channel",
        "duration_ms": 212000,
        "thumbnail_url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/maxresdefault.jpg",
    }

    def mock_fetch_metadata(*args, **kwargs):
        return mock_metadata

    monkeypatch.setattr(YoutubeStrategy, "fetch_metadata", mock_fetch_metadata)
    monkeypatch.setattr(
        YoutubeStrategy,
        "fetch_metadata_async",
        AsyncMock(return_value=mock_metadata),
    )

    response = assets_api_client.post(
        "/assets/youtubes",
        json={
            "title": "My YouTube Video",
            "youtube_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "note": "Test note",
            "meta": {"category": "music"},
        },
    )
    assert response.status_code == 200

    item = response.json()["item"]
    assert item["title"] == "My YouTube Video"
    assert item["type"] == "youtube"
    assert item["storage_path"] == ""
    assert item["video_id"] == "dQw4w9WgXcQ"
    assert item["youtube_url"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert item["channel_name"] == "Test Channel"
    assert item["duration_ms"] == 212000
    assert item["thumbnail_url"] == "https://i.ytimg.com/vi/dQw4w9WgXcQ/maxresdefault.jpg"

    repo = AssetItemRepository(session=async_db_test)
    stored_item = await repo.get_by_title("My YouTube Video")
    assert stored_item is not None
    assert stored_item.type.value == "youtube"

    youtube_repo = AssetItemYoutubeRepository(session=async_db_test)
    stored_youtube_records = await youtube_repo.get_by("asset_item_id", stored_item.id)
    assert stored_youtube_records
    assert stored_youtube_records[0].video_id == "dQw4w9WgXcQ"


def test_create_youtube_asset_invalid_url(assets_api_client) -> None:
    response = assets_api_client.post(
        "/assets/youtubes",
        json={
            "title": "Invalid Video",
            "youtube_url": "https://example.com/not-youtube",
            "note": "",
            "meta": {},
        },
    )

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert "Invalid YouTube URL" in detail or "Failed to extract video ID" in detail


@pytest.mark.asyncio
async def test_strategy_pattern_audio_creation(
    assets_api_client,
    configure_upload_dirs,
    async_db_test,
) -> None:
    audio_bytes = b"strategy test audio"
    files = {
        "file": ("strategy_test.mp3", io.BytesIO(audio_bytes), "audio/mpeg"),
    }
    data = {
        "title": "Strategy Audio Test",
        "duration_ms": "3000",
        "note": "Testing Strategy Pattern",
        "meta": json.dumps({"test": "strategy"}),
    }

    response = assets_api_client.post("/assets/audios", files=files, data=data)
    assert response.status_code == 200
    assert response.json()["item"]["title"] == "Strategy Audio Test"

    repo = AssetItemRepository(session=async_db_test)
    stored_item = await repo.get_by_title("Strategy Audio Test")
    assert stored_item is not None
    assert stored_item.type.value == "audio"


@pytest.mark.asyncio
async def test_strategy_pattern_video_creation(
    assets_api_client,
    configure_upload_dirs,
    async_db_test,
) -> None:
    video_bytes = b"strategy test video"
    files = {
        "file": ("strategy_test.mp4", io.BytesIO(video_bytes), "video/mp4"),
    }
    data = {
        "title": "Strategy Video Test",
        "width": "3840",
        "height": "2160",
        "fps": "60",
        "duration_ms": "10000",
        "codec": "h265",
        "note": "Testing Strategy Pattern",
        "meta": json.dumps({"test": "strategy", "quality": "4K"}),
    }

    response = assets_api_client.post("/assets/videos", files=files, data=data)
    assert response.status_code == 200
    assert response.json()["item"]["title"] == "Strategy Video Test"

    repo = AssetItemRepository(session=async_db_test)
    stored_item = await repo.get_by_title("Strategy Video Test")
    assert stored_item is not None
    assert stored_item.type.value == "video"
