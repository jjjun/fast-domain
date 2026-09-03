from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel


async def _get_youtube_records_by_asset_item_id(session, asset_item_id: int):
    stmt = select(AssetItemYoutubeModel).where(
        AssetItemYoutubeModel.asset_item_id == asset_item_id
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


@pytest.mark.asyncio
async def test_update_youtube_download_settings(
    assets_api_client,
    youtube_metadata_stub,
    async_db_test,
) -> None:
    create_response = assets_api_client.post(
        "/assets/youtubes",
        json={
            "title": "Download target",
            "youtube_url": youtube_metadata_stub["youtube_url"],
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
    youtube_metadata_stub,
    monkeypatch: pytest.MonkeyPatch,
    async_db_test,
) -> None:
    from fast_domain.config import config

    monkeypatch.setattr(config.assets, "youtube_download_enabled", True)
    monkeypatch.setattr(config.arq, "enable", True)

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
            "youtube_url": youtube_metadata_stub["youtube_url"],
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
    youtube_metadata_stub,
    monkeypatch: pytest.MonkeyPatch,
    async_db_test,
) -> None:
    from fast_domain.config import config

    monkeypatch.setattr(config.assets, "youtube_download_enabled", True)
    monkeypatch.setattr(config.arq, "enable", True)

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
            "youtube_url": youtube_metadata_stub["youtube_url"],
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
    youtube_metadata_stub,
    monkeypatch: pytest.MonkeyPatch,
    async_db_test,
) -> None:
    from fast_domain.assets.models.asset_item_youtube import YoutubeDownloadStatus

    abort_job = AsyncMock(return_value=True)
    monkeypatch.setattr(
        "fast_domain.assets.services.youtube_download_orchestrator._abort_arq_job",
        abort_job,
    )

    create_response = assets_api_client.post(
        "/assets/youtubes",
        json={
            "title": "Queued cancel target",
            "youtube_url": youtube_metadata_stub["youtube_url"],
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
    youtube_metadata_stub,
    async_db_test,
) -> None:
    from fast_domain.assets.models.asset_item_youtube import YoutubeDownloadStatus

    create_response = assets_api_client.post(
        "/assets/youtubes",
        json={
            "title": "Processing cancel target",
            "youtube_url": youtube_metadata_stub["youtube_url"],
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
    youtube_metadata_stub,
    async_db_test,
) -> None:
    from fast_domain.assets.models.asset_item_youtube import YoutubeDownloadStatus

    download_path = configure_upload_dirs / "assets" / "youtube" / "download.mp4"
    download_path.parent.mkdir(parents=True, exist_ok=True)
    download_path.write_bytes(b"downloaded media")

    create_response = assets_api_client.post(
        "/assets/youtubes",
        json={
            "title": "Download delete target",
            "youtube_url": youtube_metadata_stub["youtube_url"],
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
    youtube_metadata_stub,
    async_db_test,
) -> None:
    from fast_domain.assets.models.asset_item_youtube import YoutubeDownloadStatus

    create_response = assets_api_client.post(
        "/assets/youtubes",
        json={
            "title": "Download delete processing target",
            "youtube_url": youtube_metadata_stub["youtube_url"],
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
    youtube_metadata_stub,
    monkeypatch: pytest.MonkeyPatch,
    async_db_test,
) -> None:
    from fast_domain.assets.models.asset_item_youtube import YoutubeDownloadStatus
    from fast_domain.assets.services.youtube_download_cleanup import (
        YoutubeDownloadFileDeletionError,
    )

    create_response = assets_api_client.post(
        "/assets/youtubes",
        json={
            "title": "Download locked delete target",
            "youtube_url": youtube_metadata_stub["youtube_url"],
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
    youtube_metadata_stub,
    monkeypatch: pytest.MonkeyPatch,
    async_db_test,
) -> None:
    from fast_domain.assets.models.asset_item_youtube import YoutubeDownloadStatus
    from fast_domain.config import config

    monkeypatch.setattr(config.assets, "youtube_download_enabled", True)
    monkeypatch.setattr(config.arq, "enable", True)

    create_response = assets_api_client.post(
        "/assets/youtubes",
        json={
            "title": "Manual download target",
            "youtube_url": youtube_metadata_stub["youtube_url"],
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
    youtube_metadata_stub,
    monkeypatch: pytest.MonkeyPatch,
    async_db_test,
) -> None:
    from fast_domain.config import config

    monkeypatch.setattr(config.assets, "youtube_download_enabled", False)

    create_response = assets_api_client.post(
        "/assets/youtubes",
        json={
            "title": "Disabled download request target",
            "youtube_url": youtube_metadata_stub["youtube_url"],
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
