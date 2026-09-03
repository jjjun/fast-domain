from __future__ import annotations

import io
import json
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel
from fast_domain.assets.repositories.asset_item import AssetItemRepository
from fast_domain.assets.repositories.asset_item_audio import AssetItemAudioRepository
from fast_domain.assets.repositories.asset_item_video import AssetItemVideoRepository
from fast_domain.assets.strategies import StrategyFactory
from fast_domain.assets.strategies.youtube_strategy import YoutubeStrategy

MP3_BYTES = b"ID3\x04\x00\x00\x00\x00\x00\x00audio data"
MP4_BYTES = b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00video data"
WEBM_BYTES = b"\x1a\x45\xdf\xa3webm data"


async def _get_youtube_records_by_asset_item_id(session, asset_item_id: int):
    stmt = select(AssetItemYoutubeModel).where(
        AssetItemYoutubeModel.asset_item_id == asset_item_id
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


def _post_audio_asset(
    assets_api_client,
    *,
    title: str | None = "Sample Audio",
    group: str = "general",
    audio_bytes: bytes = MP3_BYTES,
    duration_ms: str = "1234",
    note: str = "Sample note",
    meta: dict | None = None,
):
    files = {
        "file": ("sample.mp3", io.BytesIO(audio_bytes), "audio/mpeg"),
    }
    data = {
        "group": group,
        "duration_ms": duration_ms,
        "note": note,
        "meta": json.dumps(meta or {"language": "ja"}),
    }
    if title is not None:
        data["title"] = title
    return assets_api_client.post("/assets/audios", files=files, data=data)


def _post_video_asset(
    assets_api_client,
    *,
    title: str | None = "Sample Video",
    group: str = "general",
    video_bytes: bytes = MP4_BYTES,
    width: str = "1920",
    height: str = "1080",
    fps: str = "30",
    duration_ms: str = "5432",
    codec: str = "h264",
    note: str = "Sample note",
    meta: dict | None = None,
):
    files = {
        "file": ("sample.mp4", io.BytesIO(video_bytes), "video/mp4"),
    }
    data = {
        "group": group,
        "width": width,
        "height": height,
        "fps": fps,
        "duration_ms": duration_ms,
        "codec": codec,
        "note": note,
        "meta": json.dumps(meta or {"language": "ja"}),
    }
    if title is not None:
        data["title"] = title
    return assets_api_client.post("/assets/videos", files=files, data=data)


@pytest.mark.asyncio
async def test_create_audio_asset_upload(
    assets_api_client,
    configure_upload_dirs,
    async_db_test,
) -> None:
    audio_bytes = MP3_BYTES
    response = _post_audio_asset(assets_api_client, audio_bytes=audio_bytes)
    assert response.status_code == 200

    item = response.json()["item"]
    assert item["title"] == "Sample Audio"
    assert item["type"] == "audio"
    assert item["size_bytes"] == len(audio_bytes)
    assert item["duration_ms"] == 1234
    assert item["content_url"] == f"/media/assets/{item['id']}"
    assert item["visibility"] == "authenticated"

    repo = AssetItemRepository(session=async_db_test)
    stored_item = await repo.get_by("title", "Sample Audio", single=True)
    assert stored_item is not None
    assert stored_item.storage_path.startswith("assets/general/")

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
    video_bytes = MP4_BYTES
    response = _post_video_asset(assets_api_client, video_bytes=video_bytes)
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
    assert item["content_url"] == f"/media/assets/{item['id']}"
    assert item["visibility"] == "authenticated"

    repo = AssetItemRepository(session=async_db_test)
    stored_item = await repo.get_by("title", "Sample Video", single=True)
    assert stored_item is not None

    video_repo = AssetItemVideoRepository(session=async_db_test)
    stored_video_records = await video_repo.get_by("asset_item_id", stored_item.id)
    assert stored_video_records
    assert stored_video_records[0].width == 1920
    assert stored_video_records[0].height == 1080
    assert stored_video_records[0].fps == 30
    assert stored_video_records[0].duration_ms == 5432
    assert stored_video_records[0].codec == "h264"


def test_create_audio_asset_upload_with_group_override(
    assets_api_client,
    configure_upload_dirs,
) -> None:
    response = _post_audio_asset(
        assets_api_client,
        group="anime",
        audio_bytes=MP3_BYTES,
    )

    assert response.status_code == 200
    item = response.json()["item"]
    assert item["content_url"] == f"/media/assets/{item['id']}"


@pytest.mark.asyncio
async def test_update_audio_asset_allows_title_and_note_only(
    assets_api_client,
    configure_upload_dirs,
    async_db_test,
) -> None:
    create_response = _post_audio_asset(assets_api_client, title="Before Audio", note="before note")
    assert create_response.status_code == 200

    item_id = create_response.json()["item"]["id"]
    update_response = assets_api_client.patch(
        f"/assets/items/{item_id}",
        json={
            "title": "After Audio",
            "note": "after note",
        },
    )

    assert update_response.status_code == 200
    item = update_response.json()["item"]
    assert item["title"] == "After Audio"
    assert item["note"] == "after note"
    assert item["duration_ms"] == 1234

    repo = AssetItemRepository(session=async_db_test)
    stored_item = await repo.get_by_id(item_id)
    assert stored_item is not None
    assert stored_item.title == "After Audio"
    assert stored_item.note == "after note"

    audio_repo = AssetItemAudioRepository(session=async_db_test)
    stored_audio_records = await audio_repo.get_by("asset_item_id", item_id)
    assert stored_audio_records[0].duration_ms == 1234


def test_update_audio_asset_rejects_duration_change(
    assets_api_client,
    configure_upload_dirs,
) -> None:
    create_response = _post_audio_asset(assets_api_client)
    assert create_response.status_code == 200

    item_id = create_response.json()["item"]["id"]
    update_response = assets_api_client.patch(
        f"/assets/items/{item_id}",
        json={
            "duration_ms": 9999,
        },
    )

    assert update_response.status_code == 422
    assert any(
        detail["type"] == "extra_forbidden" and detail["loc"][-1] == "duration_ms"
        for detail in update_response.json()["detail"]
    )


@pytest.mark.asyncio
async def test_update_audio_asset_allows_license_metadata(
    assets_api_client,
    configure_upload_dirs,
    async_db_test,
) -> None:
    create_response = _post_audio_asset(assets_api_client, title="License Audio")
    assert create_response.status_code == 200

    item_id = create_response.json()["item"]["id"]
    update_response = assets_api_client.patch(
        f"/assets/items/{item_id}",
        json={
            "license_status": "approved",
            "license_url": "https://example.com/license",
            "license_note": "cleared for commercial use",
            "attribution": "Photo by Example",
        },
    )

    assert update_response.status_code == 200
    item = update_response.json()["item"]
    assert item["license_status"] == "approved"
    assert item["license_url"] == "https://example.com/license"
    assert item["license_note"] == "cleared for commercial use"
    assert item["attribution"] == "Photo by Example"

    repo = AssetItemRepository(session=async_db_test)
    stored_item = await repo.get_by_id(item_id)
    assert stored_item is not None
    assert stored_item.license_status.value == "approved"
    assert stored_item.license_url == "https://example.com/license"


def test_update_audio_asset_rejects_invalid_license_status(
    assets_api_client,
    configure_upload_dirs,
) -> None:
    create_response = _post_audio_asset(assets_api_client)
    assert create_response.status_code == 200

    item_id = create_response.json()["item"]["id"]
    update_response = assets_api_client.patch(
        f"/assets/items/{item_id}",
        json={
            "license_status": "not_a_valid_status",
        },
    )

    assert update_response.status_code == 422


def test_create_audio_asset_generates_title_from_filename(
    assets_api_client,
    configure_upload_dirs,
) -> None:
    response = _post_audio_asset(
        assets_api_client,
        title=None,
        audio_bytes=MP3_BYTES,
    )

    assert response.status_code == 200
    assert response.json()["item"]["title"] == "sample"


def test_create_video_asset_generates_title_from_filename(
    assets_api_client,
    configure_upload_dirs,
) -> None:
    response = _post_video_asset(
        assets_api_client,
        title="   ",
        video_bytes=MP4_BYTES,
    )

    assert response.status_code == 200
    assert response.json()["item"]["title"] == "sample"


def test_create_video_asset_rejects_non_mp4(
    assets_api_client,
    configure_upload_dirs,
) -> None:
    files = {
        "file": ("sample.webm", io.BytesIO(WEBM_BYTES), "video/webm"),
    }
    data = {
        "title": "Non-MP4 Video Test",
    }

    response = assets_api_client.post("/assets/videos", files=files, data=data)
    assert response.status_code == 422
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
    assert item["content_url"] is None
    assert item["visibility"] == "authenticated"
    assert item["video_id"] == "dQw4w9WgXcQ"
    assert item["youtube_url"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert item["channel_name"] == "Test Channel"
    assert item["duration_ms"] == 212000
    assert item["thumbnail_url"] == "https://i.ytimg.com/vi/dQw4w9WgXcQ/maxresdefault.jpg"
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
    assert stored_youtube_records[0].video_id == "dQw4w9WgXcQ"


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


@pytest.mark.asyncio
async def test_update_youtube_download_settings(
    assets_api_client,
    monkeypatch: pytest.MonkeyPatch,
    async_db_test,
) -> None:
    mock_metadata = {
        "video_id": "abc123xyz00",
        "youtube_url": "https://www.youtube.com/watch?v=abc123xyz00",
        "channel_name": "Test Channel",
        "duration_ms": 1000,
        "thumbnail_url": "https://i.ytimg.com/vi/abc123xyz00/maxresdefault.jpg",
    }
    monkeypatch.setattr(
        YoutubeStrategy,
        "fetch_metadata_async",
        AsyncMock(return_value=mock_metadata),
    )

    create_response = assets_api_client.post(
        "/assets/youtubes",
        json={
            "title": "Download target",
            "youtube_url": "https://www.youtube.com/watch?v=abc123xyz00",
            "note": "",
            "meta": {},
        },
    )
    assert create_response.status_code == 200
    item_id = create_response.json()["item"]["id"]

    response = assets_api_client.patch(
        f"/assets/youtubes/{item_id}/download",
        json={
            "download_requested": True,
            "download_mode": "audio_only",
        },
    )

    assert response.status_code == 200
    item = response.json()["item"]
    assert item["download_requested"] is True
    assert item["download_mode"] == "audio_only"

    stored_youtube_records = await _get_youtube_records_by_asset_item_id(
        async_db_test, item_id
    )
    assert stored_youtube_records[0].download_requested is True
    assert stored_youtube_records[0].download_mode.value == "audio_only"


@pytest.mark.asyncio
async def test_request_youtube_download_enqueues_task_and_updates_lifecycle(
    assets_api_client,
    monkeypatch: pytest.MonkeyPatch,
    async_db_test,
) -> None:
    from fast_domain.config import config

    mock_metadata = {
        "video_id": "req123xyz00",
        "youtube_url": "https://www.youtube.com/watch?v=req123xyz00",
        "channel_name": "Test Channel",
        "duration_ms": 1000,
        "thumbnail_url": "https://i.ytimg.com/vi/req123xyz00/maxresdefault.jpg",
    }
    monkeypatch.setattr(config.assets, "youtube_download_enabled", True)
    monkeypatch.setattr(config.arq, "enable", True)
    monkeypatch.setattr(
        YoutubeStrategy,
        "fetch_metadata_async",
        AsyncMock(return_value=mock_metadata),
    )

    async def fake_enqueue(task_name, **kwargs):
        assert task_name == "assets.youtube.download"
        assert kwargs == {"asset_ids": str(item_id), "force": False}
        return {
            "task_log_id": 123,
            "arq_job_id": "job-123",
            "status": "queued",
        }

    monkeypatch.setattr(
        "fast_domain.assets.services.youtube_download_orchestrator.enqueue_invoke_task_allowing_duplicate_task_log",
        fake_enqueue,
    )

    create_response = assets_api_client.post(
        "/assets/youtubes",
        json={
            "title": "Download request target",
            "youtube_url": "https://www.youtube.com/watch?v=req123xyz00",
            "note": "",
            "meta": {},
        },
    )
    assert create_response.status_code == 200
    item_id = create_response.json()["item"]["id"]

    response = assets_api_client.post(
        f"/assets/youtubes/{item_id}/download-request",
        json={"download_mode": "video_only"},
    )

    assert response.status_code == 200
    body = response.json()
    item = body["item"]
    assert body["task_log_id"] == 123
    assert body["arq_job_id"] == "job-123"
    assert body["status"] == "queued"
    assert item["download_requested"] is True
    assert item["download_mode"] == "video_only"
    assert item["download_status"] == "queued"
    assert item["download_task_log_id"] == 123
    assert item["download_arq_job_id"] == "job-123"
    assert item["download_requested_at"] is not None
    assert item["download_started_at"] is None
    assert item["download_finished_at"] is None
    assert item["download_error"] == ""

    stored_youtube_records = await _get_youtube_records_by_asset_item_id(
        async_db_test, item_id
    )
    stored = stored_youtube_records[0]
    assert stored.download_requested is True
    assert stored.download_mode.value == "video_only"
    assert stored.download_status.value == "queued"
    assert stored.download_task_log_id == 123
    assert stored.download_arq_job_id == "job-123"
    assert stored.download_requested_at is not None

    second_response = assets_api_client.post(
        f"/assets/youtubes/{item_id}/download-request",
        json={"download_mode": "audio_only"},
    )

    assert second_response.status_code == 409


@pytest.mark.asyncio
async def test_request_youtube_download_enqueue_failure_marks_failed_without_queued_job(
    assets_api_client,
    monkeypatch: pytest.MonkeyPatch,
    async_db_test,
) -> None:
    from fast_domain.config import config

    mock_metadata = {
        "video_id": "fail123xyz0",
        "youtube_url": "https://www.youtube.com/watch?v=fail123xyz0",
        "channel_name": "Test Channel",
        "duration_ms": 1000,
        "thumbnail_url": "https://i.ytimg.com/vi/fail123xyz0/maxresdefault.jpg",
    }
    monkeypatch.setattr(config.assets, "youtube_download_enabled", True)
    monkeypatch.setattr(config.arq, "enable", True)
    monkeypatch.setattr(
        YoutubeStrategy,
        "fetch_metadata_async",
        AsyncMock(return_value=mock_metadata),
    )

    async def fake_enqueue(task_name, **kwargs):
        raise RuntimeError("redis unavailable\nwith control\tchars")

    monkeypatch.setattr(
        "fast_domain.assets.services.youtube_download_orchestrator.enqueue_invoke_task_allowing_duplicate_task_log",
        fake_enqueue,
    )

    create_response = assets_api_client.post(
        "/assets/youtubes",
        json={
            "title": "Download request enqueue failure target",
            "youtube_url": "https://www.youtube.com/watch?v=fail123xyz0",
            "note": "",
            "meta": {},
        },
    )
    assert create_response.status_code == 200
    item_id = create_response.json()["item"]["id"]

    response = assets_api_client.post(
        f"/assets/youtubes/{item_id}/download-request",
        json={},
    )

    assert response.status_code == 503
    stored = (
        await _get_youtube_records_by_asset_item_id(async_db_test, item_id)
    )[0]
    assert stored.download_requested is True
    assert stored.download_status.value == "failed"
    assert stored.download_task_log_id is None
    assert stored.download_arq_job_id is None
    assert stored.download_error == (
        "Failed to enqueue YouTube download: redis unavailable with control chars"
    )
    # Every FAILED transition resets the best-effort progress columns
    # (fast-domain#355), including this enqueue-failure path.
    assert stored.download_progress_percent is None
    assert stored.download_progress_stage is None
    assert stored.download_progress_updated_at is None


@pytest.mark.asyncio
async def test_update_youtube_download_settings_cancels_queued_job(
    assets_api_client,
    monkeypatch: pytest.MonkeyPatch,
    async_db_test,
) -> None:
    from fast_domain.assets.models.asset_item_youtube import YoutubeDownloadStatus

    mock_metadata = {
        "video_id": "can123xyz00",
        "youtube_url": "https://www.youtube.com/watch?v=can123xyz00",
        "channel_name": "Test Channel",
        "duration_ms": 1000,
        "thumbnail_url": "https://i.ytimg.com/vi/can123xyz00/maxresdefault.jpg",
    }
    monkeypatch.setattr(
        YoutubeStrategy,
        "fetch_metadata_async",
        AsyncMock(return_value=mock_metadata),
    )
    abort_job = AsyncMock(return_value=True)
    monkeypatch.setattr(
        "fast_domain.assets.services.youtube_download_orchestrator._abort_arq_job",
        abort_job,
    )

    create_response = assets_api_client.post(
        "/assets/youtubes",
        json={
            "title": "Queued cancel target",
            "youtube_url": "https://www.youtube.com/watch?v=can123xyz00",
            "note": "",
            "meta": {},
        },
    )
    assert create_response.status_code == 200
    item_id = create_response.json()["item"]["id"]

    stored = (
        await _get_youtube_records_by_asset_item_id(async_db_test, item_id)
    )[0]
    stored.download_requested = True
    stored.download_status = YoutubeDownloadStatus.QUEUED
    stored.download_task_log_id = 123
    stored.download_arq_job_id = "job-cancel"
    await async_db_test.commit()

    response = assets_api_client.patch(
        f"/assets/youtubes/{item_id}/download",
        json={"download_requested": False},
    )

    assert response.status_code == 200
    item = response.json()["item"]
    assert item["download_requested"] is False
    assert item["download_status"] == "none"
    assert item["download_task_log_id"] is None
    assert item["download_arq_job_id"] is None
    abort_job.assert_awaited_once_with("job-cancel")

    stored = (
        await _get_youtube_records_by_asset_item_id(async_db_test, item_id)
    )[0]
    assert stored.download_requested is False
    assert stored.download_status.value == "none"
    assert stored.download_task_log_id is None
    assert stored.download_arq_job_id is None


@pytest.mark.asyncio
async def test_update_youtube_download_settings_rejects_processing_cancel(
    assets_api_client,
    monkeypatch: pytest.MonkeyPatch,
    async_db_test,
) -> None:
    from fast_domain.assets.models.asset_item_youtube import YoutubeDownloadStatus

    mock_metadata = {
        "video_id": "pro123xyz00",
        "youtube_url": "https://www.youtube.com/watch?v=pro123xyz00",
        "channel_name": "Test Channel",
        "duration_ms": 1000,
        "thumbnail_url": "https://i.ytimg.com/vi/pro123xyz00/maxresdefault.jpg",
    }
    monkeypatch.setattr(
        YoutubeStrategy,
        "fetch_metadata_async",
        AsyncMock(return_value=mock_metadata),
    )

    create_response = assets_api_client.post(
        "/assets/youtubes",
        json={
            "title": "Processing cancel target",
            "youtube_url": "https://www.youtube.com/watch?v=pro123xyz00",
            "note": "",
            "meta": {},
        },
    )
    assert create_response.status_code == 200
    item_id = create_response.json()["item"]["id"]

    stored = (
        await _get_youtube_records_by_asset_item_id(async_db_test, item_id)
    )[0]
    stored.download_requested = True
    stored.download_status = YoutubeDownloadStatus.PROCESSING
    stored.download_task_log_id = 456
    stored.download_arq_job_id = "job-processing"
    await async_db_test.commit()

    response = assets_api_client.patch(
        f"/assets/youtubes/{item_id}/download",
        json={"download_requested": False},
    )

    assert response.status_code == 409
    assert "processing" in response.json()["detail"]


@pytest.mark.asyncio
async def test_delete_youtube_download_media_resets_download_state(
    assets_api_client,
    configure_upload_dirs,
    monkeypatch: pytest.MonkeyPatch,
    async_db_test,
) -> None:
    from fast_domain.assets.models.asset_item_youtube import YoutubeDownloadStatus

    mock_metadata = {
        "video_id": "del123xyz00",
        "youtube_url": "https://www.youtube.com/watch?v=del123xyz00",
        "channel_name": "Test Channel",
        "duration_ms": 1000,
        "thumbnail_url": "https://i.ytimg.com/vi/del123xyz00/maxresdefault.jpg",
    }
    monkeypatch.setattr(
        YoutubeStrategy,
        "fetch_metadata_async",
        AsyncMock(return_value=mock_metadata),
    )

    download_path = configure_upload_dirs / "assets" / "youtube" / "download.mp4"
    download_path.parent.mkdir(parents=True, exist_ok=True)
    download_path.write_bytes(b"downloaded media")

    create_response = assets_api_client.post(
        "/assets/youtubes",
        json={
            "title": "Download delete target",
            "youtube_url": "https://www.youtube.com/watch?v=del123xyz00",
            "note": "",
            "meta": {},
        },
    )
    assert create_response.status_code == 200
    item_id = create_response.json()["item"]["id"]

    stored = (
        await _get_youtube_records_by_asset_item_id(async_db_test, item_id)
    )[0]
    stored.download_requested = True
    stored.download_status = YoutubeDownloadStatus.DOWNLOADED
    stored.download_storage_path = "assets/youtube/download.mp4"
    stored.download_size_bytes = len(b"downloaded media")
    stored.download_task_log_id = 123
    stored.download_arq_job_id = "job-delete"
    await async_db_test.commit()

    response = assets_api_client.delete(f"/assets/youtubes/{item_id}/download")

    assert response.status_code == 200
    body = response.json()
    item = body["item"]
    assert body["status"] == "deleted"
    assert body["file_deleted"] is True
    assert item["download_requested"] is False
    assert item["download_status"] == "none"
    assert item["download_task_log_id"] is None
    assert item["download_arq_job_id"] is None
    assert item["download_content_url"] is None
    assert item["download_audio_content_url"] is None
    assert item["download_video_content_url"] is None
    assert download_path.exists() is False

    stored = (
        await _get_youtube_records_by_asset_item_id(async_db_test, item_id)
    )[0]
    assert stored.download_requested is False
    assert stored.download_status.value == "none"
    assert stored.download_storage_path is None
    assert stored.download_size_bytes == 0


@pytest.mark.asyncio
async def test_delete_youtube_download_media_rejects_processing(
    assets_api_client,
    monkeypatch: pytest.MonkeyPatch,
    async_db_test,
) -> None:
    from fast_domain.assets.models.asset_item_youtube import YoutubeDownloadStatus

    mock_metadata = {
        "video_id": "dpr123xyz00",
        "youtube_url": "https://www.youtube.com/watch?v=dpr123xyz00",
        "channel_name": "Test Channel",
        "duration_ms": 1000,
        "thumbnail_url": "https://i.ytimg.com/vi/dpr123xyz00/maxresdefault.jpg",
    }
    monkeypatch.setattr(
        YoutubeStrategy,
        "fetch_metadata_async",
        AsyncMock(return_value=mock_metadata),
    )

    create_response = assets_api_client.post(
        "/assets/youtubes",
        json={
            "title": "Download delete processing target",
            "youtube_url": "https://www.youtube.com/watch?v=dpr123xyz00",
            "note": "",
            "meta": {},
        },
    )
    assert create_response.status_code == 200
    item_id = create_response.json()["item"]["id"]

    stored = (
        await _get_youtube_records_by_asset_item_id(async_db_test, item_id)
    )[0]
    stored.download_status = YoutubeDownloadStatus.PROCESSING
    await async_db_test.commit()

    response = assets_api_client.delete(f"/assets/youtubes/{item_id}/download")

    assert response.status_code == 409
    assert "processing" in response.json()["detail"]


@pytest.mark.asyncio
async def test_delete_youtube_download_media_reports_locked_file_without_reset(
    assets_api_client,
    monkeypatch: pytest.MonkeyPatch,
    async_db_test,
) -> None:
    from fast_domain.assets.models.asset_item_youtube import YoutubeDownloadStatus
    from fast_domain.assets.services.youtube_download_cleanup import (
        YoutubeDownloadFileDeletionError,
    )

    mock_metadata = {
        "video_id": "dlk123xyz00",
        "youtube_url": "https://www.youtube.com/watch?v=dlk123xyz00",
        "channel_name": "Test Channel",
        "duration_ms": 1000,
        "thumbnail_url": "https://i.ytimg.com/vi/dlk123xyz00/maxresdefault.jpg",
    }
    monkeypatch.setattr(
        YoutubeStrategy,
        "fetch_metadata_async",
        AsyncMock(return_value=mock_metadata),
    )

    create_response = assets_api_client.post(
        "/assets/youtubes",
        json={
            "title": "Download locked delete target",
            "youtube_url": "https://www.youtube.com/watch?v=dlk123xyz00",
            "note": "",
            "meta": {},
        },
    )
    assert create_response.status_code == 200
    item_id = create_response.json()["item"]["id"]

    stored = (
        await _get_youtube_records_by_asset_item_id(async_db_test, item_id)
    )[0]
    stored.download_requested = True
    stored.download_status = YoutubeDownloadStatus.DOWNLOADED
    stored.download_storage_path = "assets/youtube/locked.mp4"
    stored.download_size_bytes = 123
    await async_db_test.commit()

    def fake_delete_files(youtube):
        raise YoutubeDownloadFileDeletionError(
            youtube.download_storage_path,
            "Downloaded YouTube file could not be deleted because it is in use",
        )

    monkeypatch.setattr(
        "fast_domain.assets.services.youtube_download_orchestrator.delete_youtube_download_files",
        fake_delete_files,
    )

    response = assets_api_client.delete(f"/assets/youtubes/{item_id}/download")

    assert response.status_code == 409
    assert "could not be deleted" in response.json()["detail"]
    stored = (
        await _get_youtube_records_by_asset_item_id(async_db_test, item_id)
    )[0]
    assert stored.download_requested is True
    assert stored.download_status == YoutubeDownloadStatus.DOWNLOADED
    assert stored.download_storage_path == "assets/youtube/locked.mp4"
    assert stored.download_size_bytes == 123


@pytest.mark.asyncio
async def test_request_youtube_download_rejects_manual_status(
    assets_api_client,
    monkeypatch: pytest.MonkeyPatch,
    async_db_test,
) -> None:
    from fast_domain.assets.models.asset_item_youtube import YoutubeDownloadStatus
    from fast_domain.config import config

    mock_metadata = {
        "video_id": "man123xyz00",
        "youtube_url": "https://www.youtube.com/watch?v=man123xyz00",
        "channel_name": "Test Channel",
        "duration_ms": 1000,
        "thumbnail_url": "https://i.ytimg.com/vi/man123xyz00/maxresdefault.jpg",
    }
    monkeypatch.setattr(config.assets, "youtube_download_enabled", True)
    monkeypatch.setattr(config.arq, "enable", True)
    monkeypatch.setattr(
        YoutubeStrategy,
        "fetch_metadata_async",
        AsyncMock(return_value=mock_metadata),
    )

    create_response = assets_api_client.post(
        "/assets/youtubes",
        json={
            "title": "Manual download target",
            "youtube_url": "https://www.youtube.com/watch?v=man123xyz00",
            "note": "",
            "meta": {},
        },
    )
    assert create_response.status_code == 200
    item_id = create_response.json()["item"]["id"]

    stored_youtube_records = await _get_youtube_records_by_asset_item_id(
        async_db_test, item_id
    )
    stored_youtube_records[0].download_status = YoutubeDownloadStatus.MANUAL
    await async_db_test.commit()

    response = assets_api_client.post(
        f"/assets/youtubes/{item_id}/download-request",
        json={},
    )

    assert response.status_code == 409
    assert "manual" in response.json()["detail"]


@pytest.mark.asyncio
async def test_request_youtube_download_rejects_when_disabled(
    assets_api_client,
    monkeypatch: pytest.MonkeyPatch,
    async_db_test,
) -> None:
    from fast_domain.config import config

    mock_metadata = {
        "video_id": "dis123xyz00",
        "youtube_url": "https://www.youtube.com/watch?v=dis123xyz00",
        "channel_name": "Test Channel",
        "duration_ms": 1000,
        "thumbnail_url": "https://i.ytimg.com/vi/dis123xyz00/maxresdefault.jpg",
    }
    monkeypatch.setattr(config.assets, "youtube_download_enabled", False)
    monkeypatch.setattr(
        YoutubeStrategy,
        "fetch_metadata_async",
        AsyncMock(return_value=mock_metadata),
    )

    create_response = assets_api_client.post(
        "/assets/youtubes",
        json={
            "title": "Disabled download request target",
            "youtube_url": "https://www.youtube.com/watch?v=dis123xyz00",
            "note": "",
            "meta": {},
        },
    )
    assert create_response.status_code == 200
    item_id = create_response.json()["item"]["id"]

    response = assets_api_client.post(
        f"/assets/youtubes/{item_id}/download-request",
        json={},
    )

    assert response.status_code == 409
    stored_youtube_records = await _get_youtube_records_by_asset_item_id(
        async_db_test, item_id
    )
    assert stored_youtube_records[0].download_status.value == "none"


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
