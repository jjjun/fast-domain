import threading
from unittest.mock import AsyncMock, Mock

import pytest

from fast_domain.assets.models.asset_item import AssetType
from fast_domain.assets.models.asset_item_job_log import AssetItemJobLogModel
from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    YoutubeDownloadMode,
    YoutubeDownloadStatus,
)
from fast_domain.assets.schemas.asset_item import (
    AssetItemYoutubeDownloadRequest,
    AssetItemYoutubeDownloadUpdate,
)
from fast_domain.assets.services.youtube_download_cleanup import (
    YoutubeDownloadFileDeletionError,
)
from fast_domain.assets.services.youtube_download_orchestrator import (
    delete_download,
    request_download,
    update_download_settings,
)
from fast_domain.config import config as fast_domain_config
from fast_domain.exceptions import (
    ConflictError,
    ResourceNotFoundError,
    ServiceUnavailableError,
)
from fast_domain.invoke.service import TaskNotFoundError
from tests.fixtures.assets import make_test_asset_item

pytestmark = pytest.mark.anyio

_ORCHESTRATOR = "fast_domain.assets.services.youtube_download_orchestrator"


def _make_youtube(**overrides) -> AssetItemYoutubeModel:
    defaults = dict(
        asset_item_id=1,
        video_id="abc123xyz00",
        youtube_url="https://www.youtube.com/watch?v=abc123xyz00",
        download_status=YoutubeDownloadStatus.NONE,
    )
    defaults.update(overrides)
    return AssetItemYoutubeModel(**defaults)


def _make_asset(youtube):
    asset = make_test_asset_item(id=1, title="YT asset", type=AssetType.YOUTUBE)
    asset.youtube = youtube
    return asset


def _patch_asset_item_service(monkeypatch, asset):
    fake_service = Mock()
    fake_service.get_asset_by_id = AsyncMock(return_value=asset)
    monkeypatch.setattr(f"{_ORCHESTRATOR}.AssetItemService", lambda **kwargs: fake_service)
    return fake_service


def _make_session():
    session = Mock()
    session.commit = AsyncMock()
    session.refresh = AsyncMock()
    return session


async def test_request_download_raises_conflict_when_feature_disabled(monkeypatch):
    monkeypatch.setattr(fast_domain_config.assets, "youtube_download_enabled", False)
    session = _make_session()

    with pytest.raises(ConflictError, match="YouTube download is disabled"):
        await request_download(session, 1, AssetItemYoutubeDownloadRequest())


async def test_request_download_raises_unavailable_when_arq_disabled(monkeypatch):
    monkeypatch.setattr(fast_domain_config.assets, "youtube_download_enabled", True)
    monkeypatch.setattr(fast_domain_config.arq, "enable", False)
    session = _make_session()

    with pytest.raises(ServiceUnavailableError, match="ARQ is not enabled"):
        await request_download(session, 1, AssetItemYoutubeDownloadRequest())


async def test_request_download_raises_not_found_when_asset_missing(monkeypatch):
    monkeypatch.setattr(fast_domain_config.assets, "youtube_download_enabled", True)
    monkeypatch.setattr(fast_domain_config.arq, "enable", True)
    _patch_asset_item_service(monkeypatch, None)
    session = _make_session()

    with pytest.raises(ResourceNotFoundError):
        await request_download(session, 1, AssetItemYoutubeDownloadRequest())


async def test_request_download_raises_conflict_when_already_queued(monkeypatch):
    monkeypatch.setattr(fast_domain_config.assets, "youtube_download_enabled", True)
    monkeypatch.setattr(fast_domain_config.arq, "enable", True)
    youtube = _make_youtube(download_status=YoutubeDownloadStatus.QUEUED)
    _patch_asset_item_service(monkeypatch, _make_asset(youtube))
    session = _make_session()

    with pytest.raises(ConflictError, match="already queued or processing"):
        await request_download(session, 1, AssetItemYoutubeDownloadRequest())


async def test_request_download_marks_failed_and_raises_unavailable_on_enqueue_task_not_found(
    monkeypatch,
):
    monkeypatch.setattr(fast_domain_config.assets, "youtube_download_enabled", True)
    monkeypatch.setattr(fast_domain_config.arq, "enable", True)
    youtube = _make_youtube()
    _patch_asset_item_service(monkeypatch, _make_asset(youtube))
    session = _make_session()

    async def fake_enqueue(*args, **kwargs):
        raise TaskNotFoundError("Task 'assets.youtube.download' not found")

    monkeypatch.setattr(
        f"{_ORCHESTRATOR}.enqueue_invoke_task_allowing_duplicate_task_log", fake_enqueue
    )

    with pytest.raises(ServiceUnavailableError, match="not found"):
        await request_download(session, 1, AssetItemYoutubeDownloadRequest())

    assert youtube.download_status == YoutubeDownloadStatus.FAILED
    assert "Failed to enqueue YouTube download" in youtube.download_error


async def test_request_download_marks_failed_and_raises_unavailable_on_other_enqueue_error(
    monkeypatch,
):
    monkeypatch.setattr(fast_domain_config.assets, "youtube_download_enabled", True)
    monkeypatch.setattr(fast_domain_config.arq, "enable", True)
    youtube = _make_youtube()
    _patch_asset_item_service(monkeypatch, _make_asset(youtube))
    session = _make_session()

    async def fake_enqueue(*args, **kwargs):
        raise RuntimeError("redis unavailable")

    monkeypatch.setattr(
        f"{_ORCHESTRATOR}.enqueue_invoke_task_allowing_duplicate_task_log", fake_enqueue
    )

    with pytest.raises(ServiceUnavailableError, match="Failed to enqueue YouTube download"):
        await request_download(session, 1, AssetItemYoutubeDownloadRequest())

    assert youtube.download_status == YoutubeDownloadStatus.FAILED


async def test_request_download_redacts_credentialed_url_and_token_from_client_message(
    monkeypatch,
):
    monkeypatch.setattr(fast_domain_config.assets, "youtube_download_enabled", True)
    monkeypatch.setattr(fast_domain_config.arq, "enable", True)
    youtube = _make_youtube()
    _patch_asset_item_service(monkeypatch, _make_asset(youtube))
    session = _make_session()

    async def fake_enqueue(*args, **kwargs):
        raise RuntimeError(
            "redis://user:hunter2@redis.internal:6379 unreachable po_token=abc123"
        )

    monkeypatch.setattr(
        f"{_ORCHESTRATOR}.enqueue_invoke_task_allowing_duplicate_task_log", fake_enqueue
    )

    with pytest.raises(ServiceUnavailableError) as exc_info:
        await request_download(session, 1, AssetItemYoutubeDownloadRequest())

    client_message = str(exc_info.value)
    assert "hunter2" not in client_message
    assert "abc123" not in client_message
    assert "po_token=***" in client_message
    assert "redis://***@redis.internal:6379" in client_message
    assert "hunter2" not in youtube.download_error
    assert "abc123" not in youtube.download_error


async def test_request_download_success_returns_result_and_updates_asset(monkeypatch):
    monkeypatch.setattr(fast_domain_config.assets, "youtube_download_enabled", True)
    monkeypatch.setattr(fast_domain_config.arq, "enable", True)
    youtube = _make_youtube()
    asset = _make_asset(youtube)
    _patch_asset_item_service(monkeypatch, asset)
    session = _make_session()

    async def fake_enqueue(task_name, **kwargs):
        assert task_name == "assets.youtube.download"
        assert kwargs == {"asset_ids": "1", "force": False}
        return {"task_log_id": 42, "arq_job_id": "job-42", "status": "queued"}

    monkeypatch.setattr(
        f"{_ORCHESTRATOR}.enqueue_invoke_task_allowing_duplicate_task_log", fake_enqueue
    )

    result = await request_download(
        session,
        1,
        AssetItemYoutubeDownloadRequest(download_mode=YoutubeDownloadMode.AUDIO_ONLY),
    )

    assert result.asset is asset
    assert result.task_log_id == 42
    assert result.arq_job_id == "job-42"
    assert result.status == "queued"
    assert youtube.download_task_log_id == 42
    assert youtube.download_arq_job_id == "job-42"
    assert youtube.download_status == YoutubeDownloadStatus.QUEUED
    assert youtube.download_mode == YoutubeDownloadMode.AUDIO_ONLY


async def test_update_download_settings_rejects_processing_cancel(monkeypatch):
    youtube = _make_youtube(download_status=YoutubeDownloadStatus.PROCESSING)
    _patch_asset_item_service(monkeypatch, _make_asset(youtube))
    session = _make_session()

    with pytest.raises(ConflictError, match="cannot be cancelled"):
        await update_download_settings(
            session, 1, AssetItemYoutubeDownloadUpdate(download_requested=False)
        )


async def test_update_download_settings_cancels_queued_download(monkeypatch):
    youtube = _make_youtube(
        download_status=YoutubeDownloadStatus.QUEUED,
        download_task_log_id=1,
        download_arq_job_id="job-1",
    )
    asset = _make_asset(youtube)
    _patch_asset_item_service(monkeypatch, asset)
    session = _make_session()

    abort = AsyncMock(return_value=True)
    monkeypatch.setattr(f"{_ORCHESTRATOR}._abort_arq_job", abort)

    result = await update_download_settings(
        session, 1, AssetItemYoutubeDownloadUpdate(download_requested=False)
    )

    abort.assert_awaited_once_with("job-1")
    assert result.asset is asset
    assert youtube.download_requested is False
    assert youtube.download_status == YoutubeDownloadStatus.NONE
    assert youtube.download_task_log_id is None
    assert youtube.download_arq_job_id is None

    job_logs = [
        call.args[0]
        for call in session.add.call_args_list
        if isinstance(call.args[0], AssetItemJobLogModel)
    ]
    assert len(job_logs) == 1
    job_log = job_logs[0]
    assert job_log.status == "cancelled"
    assert job_log.kind == "youtube_download"
    assert job_log.source == "api"
    assert job_log.task_log_id == 1
    assert job_log.asset_item_id == youtube.asset_item_id


async def test_update_download_settings_cancel_raises_conflict_when_abort_returns_false(
    monkeypatch,
):
    youtube = _make_youtube(
        download_status=YoutubeDownloadStatus.QUEUED,
        download_arq_job_id="job-1",
    )
    _patch_asset_item_service(monkeypatch, _make_asset(youtube))
    session = _make_session()

    monkeypatch.setattr(f"{_ORCHESTRATOR}._abort_arq_job", AsyncMock(return_value=False))

    with pytest.raises(ConflictError, match="could not be cancelled"):
        await update_download_settings(
            session, 1, AssetItemYoutubeDownloadUpdate(download_requested=False)
        )


async def test_update_download_settings_cancel_raises_unavailable_when_abort_raises(
    monkeypatch,
):
    youtube = _make_youtube(
        download_status=YoutubeDownloadStatus.QUEUED,
        download_arq_job_id="job-1",
    )
    _patch_asset_item_service(monkeypatch, _make_asset(youtube))
    session = _make_session()

    async def fake_abort(*args, **kwargs):
        raise RuntimeError("redis unavailable")

    monkeypatch.setattr(f"{_ORCHESTRATOR}._abort_arq_job", fake_abort)

    with pytest.raises(ServiceUnavailableError, match="Failed to cancel queued"):
        await update_download_settings(
            session, 1, AssetItemYoutubeDownloadUpdate(download_requested=False)
        )


@pytest.mark.parametrize(
    "status,message",
    [
        (YoutubeDownloadStatus.PROCESSING, "cannot be deleted"),
        (YoutubeDownloadStatus.QUEUED, "cancelled before deletion"),
        (YoutubeDownloadStatus.MANUAL, "cannot be deleted through this endpoint"),
    ],
)
async def test_delete_download_rejects_conflicting_statuses(monkeypatch, status, message):
    youtube = _make_youtube(download_status=status)
    _patch_asset_item_service(monkeypatch, _make_asset(youtube))
    session = _make_session()

    with pytest.raises(ConflictError, match=message):
        await delete_download(session, 1)


async def test_delete_download_propagates_file_deletion_failure_as_conflict(monkeypatch):
    youtube = _make_youtube(
        download_status=YoutubeDownloadStatus.DOWNLOADED,
        download_storage_path="assets/youtube/locked.mp4",
    )
    _patch_asset_item_service(monkeypatch, _make_asset(youtube))
    session = _make_session()

    def fake_delete_files(youtube_arg):
        raise YoutubeDownloadFileDeletionError(
            youtube_arg.download_storage_path, "could not be deleted"
        )

    monkeypatch.setattr(f"{_ORCHESTRATOR}.delete_youtube_download_files", fake_delete_files)

    with pytest.raises(ConflictError, match="could not be deleted"):
        await delete_download(session, 1)


async def test_delete_download_runs_file_deletion_off_the_event_loop(
    monkeypatch, tmp_path
):
    upload_root = tmp_path / "uploads"
    download_path = upload_root / "youtube" / "download.mp4"
    download_path.parent.mkdir(parents=True)
    download_path.write_bytes(b"video")
    monkeypatch.setattr(fast_domain_config.files, "upload_path", str(upload_root))

    youtube = _make_youtube(
        download_status=YoutubeDownloadStatus.DOWNLOADED,
        download_storage_path="youtube/download.mp4",
    )
    asset = _make_asset(youtube)
    _patch_asset_item_service(monkeypatch, asset)
    session = _make_session()

    event_loop_thread = threading.current_thread()
    call_threads: list[threading.Thread] = []

    def fake_unlink_with_retry(path, **kwargs):
        call_threads.append(threading.current_thread())
        return True

    monkeypatch.setattr(
        "fast_domain.assets.services.youtube_download_cleanup.unlink_with_retry",
        fake_unlink_with_retry,
    )

    result = await delete_download(session, 1)

    assert result.file_deleted is True
    assert len(call_threads) == 1
    assert call_threads[0] is not event_loop_thread


async def test_delete_download_success_resets_state_and_returns_result(monkeypatch):
    youtube = _make_youtube(
        download_status=YoutubeDownloadStatus.DOWNLOADED,
        download_storage_path="assets/youtube/download.mp4",
        download_requested=True,
    )
    asset = _make_asset(youtube)
    _patch_asset_item_service(monkeypatch, asset)
    session = _make_session()

    monkeypatch.setattr(f"{_ORCHESTRATOR}.delete_youtube_download_files", lambda yt: True)

    result = await delete_download(session, 1)

    assert result.asset is asset
    assert result.file_deleted is True
    assert youtube.download_requested is False
    assert youtube.download_status == YoutubeDownloadStatus.NONE
    assert youtube.download_storage_path is None
