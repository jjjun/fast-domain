from __future__ import annotations

import pytest
from sqlalchemy import select

from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel
from fast_domain.assets.repositories.asset_item import AssetItemRepository
from fast_domain.assets.strategies import StrategyFactory


async def _get_youtube_records_by_asset_item_id(session, asset_item_id: int):
    stmt = select(AssetItemYoutubeModel).where(
        AssetItemYoutubeModel.asset_item_id == asset_item_id
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


@pytest.mark.asyncio
async def test_create_youtube_asset(
    assets_api_client,
    youtube_metadata_stub,
    async_db_test,
) -> None:
    mock_metadata = youtube_metadata_stub

    response = assets_api_client.post(
        "/assets/youtubes",
        json={
            "title": "My YouTube Video",
            "youtube_url": mock_metadata["youtube_url"],
            "note": "Test note",
            "meta": {"category": "music"},
        },
    )
    assert response.status_code == 200

    item = response.json()["item"]
    assert item["title"] == "My YouTube Video"
    assert item["type"] == "youtube"
    assert item["content_url"] is None
    assert item["visibility"] == "authenticated"
    assert item["video_id"] == mock_metadata["video_id"]
    assert item["youtube_url"] == mock_metadata["youtube_url"]
    assert item["channel_name"] == mock_metadata["channel_name"]
    assert item["duration_ms"] == mock_metadata["duration_ms"]
    assert item["thumbnail_url"] == mock_metadata["thumbnail_url"]
    assert item["download_requested"] is False
    assert item["download_mode"] == "normal"
    assert item["download_status"] == "none"
    assert item["download_content_url"] is None

    repo = AssetItemRepository(session=async_db_test)
    stored_item = await repo.get_by("title", "My YouTube Video", single=True)
    assert stored_item is not None
    assert stored_item.type.value == "youtube"

    stored_youtube_records = await _get_youtube_records_by_asset_item_id(
        async_db_test, stored_item.id
    )
    assert stored_youtube_records
    assert stored_youtube_records[0].video_id == mock_metadata["video_id"]


@pytest.mark.asyncio
async def test_create_youtube_asset_accepts_short_url_with_share_query(
    assets_api_client,
    monkeypatch: pytest.MonkeyPatch,
    async_db_test,
) -> None:
    monkeypatch.setattr(StrategyFactory, "_strategies", {})
    monkeypatch.setattr(
        StrategyFactory,
        "_load_youtube_api_key",
        staticmethod(lambda: None),
    )

    response = assets_api_client.post(
        "/assets/youtubes",
        json={
            "title": "Short YouTube Video",
            "youtube_url": "https://youtu.be/Tvx-jhw2WJY?si=YF0_QCp59raNv_5b",
            "note": "",
            "meta": {},
        },
    )

    assert response.status_code == 200
    item = response.json()["item"]
    assert item["video_id"] == "Tvx-jhw2WJY"
    assert item["youtube_url"] == "https://www.youtube.com/watch?v=Tvx-jhw2WJY"
    assert item["identity_type"] == "video_id"
    assert item["identity_key"] == "Tvx-jhw2WJY"

    repo = AssetItemRepository(session=async_db_test)
    stored_item = await repo.get_by("title", "Short YouTube Video", single=True)
    assert stored_item is not None

    stored_youtube_records = await _get_youtube_records_by_asset_item_id(
        async_db_test, stored_item.id
    )
    assert stored_youtube_records
    assert stored_youtube_records[0].video_id == "Tvx-jhw2WJY"
    assert (
        stored_youtube_records[0].youtube_url
        == "https://www.youtube.com/watch?v=Tvx-jhw2WJY"
    )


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

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "Invalid YouTube URL" in detail or "Failed to extract video ID" in detail
