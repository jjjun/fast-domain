from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from fast_domain.assets.models.asset_item_job_log import AssetItemJobLogModel
from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    YoutubeDownloadMode,
    YoutubeDownloadStatus,
)
from fast_domain.assets.services.youtube_download_client import (
    YoutubeDownloadClientResult,
)
from fast_domain.assets.services.youtube_download_errors import (
    YoutubeDownloadError,
    YoutubeDownloadFailureKind,
)
from fast_domain.assets.services.youtube_download_service import YoutubeDownloadService
from fast_domain.config import config
from tests.fixtures.assets import persist_youtube_asset as persist_test_youtube_asset
from tests.fixtures.filesystem import stub_locked_unlink


@pytest.fixture(autouse=True)
def enable_youtube_download(monkeypatch):
    monkeypatch.setattr(config.assets, "youtube_download_enabled", True)


async def _persist_download_youtube_asset(db_test, **kwargs):
    kwargs.setdefault("download_requested", True)
    return await persist_test_youtube_asset(db_test, **kwargs)


class FakeDownloadClient:
    """Download client fake shared by the service's happy-path and failure tests."""

    def __init__(
        self,
        *,
        fail: bool = False,
        raise_exc: Exception | None = None,
        progress_events: list[tuple[float, str]] | None = None,
        on_progress_emitted=None,
    ):
        self.fail = fail
        self.raise_exc = raise_exc
        self.progress_events = progress_events or []
        self.on_progress_emitted = on_progress_emitted
        self.calls = []

    def download(self, youtube, *, mode, output_dir: Path, on_progress=None):
        self.calls.append(
            (
                youtube.asset_item_id,
                mode,
                youtube.download_status,
                youtube.download_started_at is not None,
            )
        )
        for index, (percent, stage) in enumerate(self.progress_events):
            if on_progress is not None:
                on_progress(percent, stage)
            if self.on_progress_emitted is not None:
                self.on_progress_emitted(index, youtube)
        if self.raise_exc is not None:
            raise self.raise_exc
        if self.fail:
            raise RuntimeError("download failed")
        output_dir.mkdir(parents=True, exist_ok=True)
        if mode == YoutubeDownloadMode.AUDIO_ONLY:
            path = output_dir / "audio.m4a"
            path.write_bytes(b"audio bytes")
            return YoutubeDownloadClientResult(audio_path=path)
        path = output_dir / "download.mp4"
        path.write_bytes(b"video bytes")
        return YoutubeDownloadClientResult(download_path=path)




def test_youtube_download_service_reports_not_found_for_missing_explicit_id(
    db_test,
    tmp_path,
):
    service = YoutubeDownloadService(session=db_test, upload_root=tmp_path)

    results = service.download_assets(asset_ids=[999])

    assert [(result.asset_id, result.status) for result in results] == [
        (999, "not_found")
    ]


async def test_youtube_download_service_stores_audio_file(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    youtube = await _persist_download_youtube_asset(
        db_test, download_mode=YoutubeDownloadMode.AUDIO_ONLY
    )
    client = FakeDownloadClient()

    service = YoutubeDownloadService(session=db_test, download_client=client)
    result = service.download_assets(asset_ids=[youtube.asset_item_id])[0]

    db_test.refresh(youtube)
    assert result.status == "downloaded"
    assert client.calls == [
        (
            youtube.asset_item_id,
            YoutubeDownloadMode.AUDIO_ONLY,
            YoutubeDownloadStatus.PROCESSING,
            True,
        )
    ]
    assert youtube.download_status == YoutubeDownloadStatus.DOWNLOADED
    assert youtube.download_started_at is not None
    assert youtube.download_finished_at is not None
    assert youtube.download_audio_storage_path
    assert youtube.download_audio_size_bytes == len(b"audio bytes")
    stored = config.files.resolve_storage_path(config.data_path, youtube.download_audio_storage_path)
    assert stored.exists()
    assert stored.read_bytes() == b"audio bytes"


class SuffixChangingDownloadClient:
    """Returns a different container on each call to simulate a format change."""

    def __init__(self):
        self.calls = 0

    def download(self, youtube, *, mode, output_dir: Path, on_progress=None):
        self.calls += 1
        output_dir.mkdir(parents=True, exist_ok=True)
        suffix = "mp4" if self.calls == 1 else "webm"
        path = output_dir / f"download.{suffix}"
        path.write_bytes(f"video bytes {self.calls}".encode())
        return YoutubeDownloadClientResult(download_path=path)


async def test_youtube_download_service_creates_new_file_when_container_changes_on_redownload(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    youtube = await _persist_download_youtube_asset(db_test, download_mode=YoutubeDownloadMode.NORMAL)
    client = SuffixChangingDownloadClient()

    service = YoutubeDownloadService(session=db_test, download_client=client)
    first_result = service.download_assets(asset_ids=[youtube.asset_item_id])[0]
    assert first_result.status == "downloaded"
    db_test.refresh(youtube)
    first_path = config.files.resolve_storage_path(
        config.data_path, youtube.download_storage_path
    )
    assert first_path.suffix == ".mp4"
    assert first_path.exists()

    second_result = service.download_assets(asset_ids=[youtube.asset_item_id])[0]
    assert second_result.status == "downloaded"
    db_test.refresh(youtube)
    second_path = config.files.resolve_storage_path(
        config.data_path, youtube.download_storage_path
    )

    assert second_path.suffix == ".webm"
    assert second_path != first_path
    assert second_path.exists()
    assert second_path.read_bytes() == b"video bytes 2"
    assert first_path.exists() is False


async def test_youtube_download_service_downloads_into_upload_root_tmp_dir_and_cleans_up(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    youtube = await _persist_download_youtube_asset(db_test)

    captured_output_dirs: list[Path] = []

    class RecordingDownloadClient(FakeDownloadClient):
        def download(self, youtube, *, mode, output_dir: Path, on_progress=None):
            captured_output_dirs.append(output_dir)
            assert output_dir.exists()
            return super().download(
                youtube, mode=mode, output_dir=output_dir, on_progress=on_progress
            )

    service = YoutubeDownloadService(session=db_test, download_client=RecordingDownloadClient())
    result = service.download_assets(asset_ids=[youtube.asset_item_id])[0]

    assert result.status == "downloaded"
    assert len(captured_output_dirs) == 1
    assert captured_output_dirs[0].parent == configure_upload_dirs / ".tmp"
    assert captured_output_dirs[0].exists() is False


async def test_youtube_download_service_removes_tmp_dir_after_failure(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    youtube = await _persist_download_youtube_asset(db_test)

    captured_output_dirs: list[Path] = []

    class RecordingFailingDownloadClient:
        def download(self, youtube, *, mode, output_dir: Path, on_progress=None):
            captured_output_dirs.append(output_dir)
            raise RuntimeError("download failed")

    service = YoutubeDownloadService(
        session=db_test, download_client=RecordingFailingDownloadClient()
    )
    result = service.download_assets(asset_ids=[youtube.asset_item_id])[0]

    assert result.status == "failed"
    assert len(captured_output_dirs) == 1
    assert captured_output_dirs[0].parent == configure_upload_dirs / ".tmp"
    assert captured_output_dirs[0].exists() is False


async def test_youtube_download_service_throttles_progress_writes_and_clears_on_success(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    youtube = await _persist_download_youtube_asset(db_test)

    clock_state = {"now": 0.0}

    def fake_clock() -> float:
        return clock_state["now"]

    observed = {"percent_after_first_event": None, "status_after_first_event": None}

    def record_and_tick(index, youtube):
        # Percent moves on every event so only the interval floor (not the
        # percent-delta threshold) suppresses events 2-5: all five land
        # within 0.4s, well under the 5s floor.
        if index == 0:
            observed["percent_after_first_event"] = youtube.download_progress_percent
            observed["status_after_first_event"] = youtube.download_status
        clock_state["now"] += 0.1

    client = FakeDownloadClient(
        progress_events=[(p, "audio") for p in (10.0, 12.0, 14.0, 16.0, 18.0)],
        on_progress_emitted=record_and_tick,
    )
    commit_calls = {"count": 0}
    original_commit = db_test.commit

    def counting_commit():
        commit_calls["count"] += 1
        original_commit()

    monkeypatch.setattr(db_test, "commit", counting_commit)

    service = YoutubeDownloadService(
        session=db_test,
        download_client=client,
        progress_clock=fake_clock,
    )
    result = service.download_assets(asset_ids=[youtube.asset_item_id])[0]

    assert result.status == "downloaded"
    assert observed["percent_after_first_event"] == 10.0
    assert observed["status_after_first_event"] == YoutubeDownloadStatus.PROCESSING
    # processing-start commit, exactly one throttled progress write (5
    # moving-percent events within 0.4s, under the 5s floor, produce 1
    # write via a raw UPDATE rather than an ORM attribute set), and the
    # final success commit.
    assert commit_calls["count"] == 3

    db_test.refresh(youtube)
    assert youtube.download_status == YoutubeDownloadStatus.DOWNLOADED
    assert youtube.download_progress_percent is None
    assert youtube.download_progress_stage is None
    assert youtube.download_progress_updated_at is None


async def test_youtube_download_service_clears_progress_after_failure(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    youtube = await _persist_download_youtube_asset(db_test)

    service = YoutubeDownloadService(
        session=db_test,
        download_client=FakeDownloadClient(progress_events=[(42.0, "audio")], fail=True),
    )
    result = service.download_assets(asset_ids=[youtube.asset_item_id])[0]

    assert result.status == "failed"
    db_test.refresh(youtube)
    assert youtube.download_status == YoutubeDownloadStatus.FAILED
    assert youtube.download_progress_percent is None
    assert youtube.download_progress_stage is None
    assert youtube.download_progress_updated_at is None






async def test_youtube_download_service_skips_when_not_requested(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    youtube = await _persist_download_youtube_asset(db_test, download_requested=False)
    client = FakeDownloadClient()

    service = YoutubeDownloadService(session=db_test, download_client=client)
    result = service.download_assets(asset_ids=[youtube.asset_item_id])[0]

    assert result.status == "skipped_not_requested"
    assert client.calls == []


async def test_youtube_download_service_skips_processing_without_force(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    youtube = await _persist_download_youtube_asset(db_test, download_status=YoutubeDownloadStatus.PROCESSING)
    client = FakeDownloadClient()

    service = YoutubeDownloadService(session=db_test, download_client=client)
    result = service.download_assets(asset_ids=[youtube.asset_item_id])[0]

    assert result.status == "skipped_processing"
    assert client.calls == []


async def test_youtube_download_service_skips_fresh_processing_even_with_force(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    youtube = await _persist_download_youtube_asset(db_test, download_status=YoutubeDownloadStatus.PROCESSING)
    youtube.download_started_at = datetime.now(timezone.utc)
    db_test.commit()
    client = FakeDownloadClient()

    service = YoutubeDownloadService(session=db_test, download_client=client)
    result = service.download_assets(asset_ids=[youtube.asset_item_id], force=True)[0]

    assert result.status == "skipped_processing"
    assert client.calls == []


async def test_youtube_download_service_claims_stale_processing_with_force(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    monkeypatch.setattr(config.assets, "youtube_download_timeout_seconds", 60)
    youtube = await _persist_download_youtube_asset(db_test, download_status=YoutubeDownloadStatus.PROCESSING)
    # Stale lease bound is youtube_download_timeout_seconds * 4; go well past it.
    youtube.download_started_at = datetime.now(timezone.utc) - timedelta(seconds=60 * 5)
    db_test.commit()
    client = FakeDownloadClient()

    service = YoutubeDownloadService(session=db_test, download_client=client)
    result = service.download_assets(asset_ids=[youtube.asset_item_id], force=True)[0]

    assert result.status == "downloaded"
    assert len(client.calls) == 1


async def test_youtube_download_service_claim_is_atomic_against_concurrent_attempt(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    # A row whose status flips to processing between candidate selection and
    # claim must produce exactly one download and one skipped_processing,
    # never two downloads of the same asset (fast-domain#346).
    youtube = await _persist_download_youtube_asset(db_test)
    youtube_id = youtube.asset_item_id

    concurrent_results = []

    class RacingDownloadClient(FakeDownloadClient):
        def download(self, youtube, *, mode, output_dir, on_progress=None):
            # Simulate a second worker claiming the same row while this
            # download is already in flight, using the same session to
            # observe the first claim's committed state.
            racer = YoutubeDownloadService(session=db_test, download_client=FakeDownloadClient())
            concurrent_results.append(racer.download_assets(asset_ids=[youtube_id])[0])
            return super().download(
                youtube, mode=mode, output_dir=output_dir, on_progress=on_progress
            )

    client = RacingDownloadClient()
    service = YoutubeDownloadService(session=db_test, download_client=client)
    result = service.download_assets(asset_ids=[youtube_id])[0]

    assert result.status == "downloaded"
    assert [r.status for r in concurrent_results] == ["skipped_processing"]


async def test_youtube_download_service_orders_candidates_by_requested_at_then_asset_id(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    shared_time = datetime.now(timezone.utc) - timedelta(minutes=10)

    no_requested_at = await _persist_download_youtube_asset(db_test, video_id="norequestat")
    no_requested_at.download_requested_at = None

    tie_a = await _persist_download_youtube_asset(db_test, video_id="tievideoaaa")
    tie_a.download_requested_at = shared_time

    tie_b = await _persist_download_youtube_asset(db_test, video_id="tievideobbb")
    tie_b.download_requested_at = shared_time

    earliest = await _persist_download_youtube_asset(db_test, video_id="earliestreq")
    earliest.download_requested_at = shared_time - timedelta(minutes=5)

    db_test.commit()

    first_tie, second_tie = sorted([tie_a, tie_b], key=lambda item: item.asset_item_id)

    service = YoutubeDownloadService(session=db_test)
    candidates = service._query_download_candidates(mode="new")

    assert candidates == [
        earliest.asset_item_id,
        first_tie.asset_item_id,
        second_tie.asset_item_id,
        no_requested_at.asset_item_id,
    ]


async def test_youtube_download_service_records_failure(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    youtube = await _persist_download_youtube_asset(db_test)
    youtube_id = youtube.id

    service = YoutubeDownloadService(
        session=db_test,
        download_client=FakeDownloadClient(fail=True),
    )
    result = service.download_assets(asset_ids=[youtube.asset_item_id])[0]

    stored = db_test.get(AssetItemYoutubeModel, youtube_id)
    assert result.status == "failed"
    assert stored.download_status == YoutubeDownloadStatus.FAILED
    assert stored.download_started_at is not None
    assert stored.download_finished_at is not None
    assert stored.download_retry_count == 1
    assert stored.download_attempted_at is not None
    assert stored.download_error == "download failed"


async def test_youtube_download_service_writes_job_log_on_success(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    youtube = await _persist_download_youtube_asset(db_test, download_mode=YoutubeDownloadMode.AUDIO_ONLY)

    service = YoutubeDownloadService(session=db_test, download_client=FakeDownloadClient())
    result = service.download_assets(asset_ids=[youtube.asset_item_id], source="api")[0]

    assert result.status == "downloaded"
    job_log = (
        db_test.query(AssetItemJobLogModel)
        .filter_by(asset_item_id=youtube.asset_item_id)
        .one()
    )
    assert job_log.kind == "youtube_download"
    assert job_log.status == "succeeded"
    assert job_log.source == "api"
    assert job_log.detail["download_mode"] == "audio_only"
    assert job_log.detail["download_audio_size_bytes"] == len(b"audio bytes")
    assert job_log.started_at is not None
    assert job_log.finished_at is not None


async def test_youtube_download_service_writes_job_log_on_failure_with_sanitized_error(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    youtube = await _persist_download_youtube_asset(db_test)
    secret_message = "redis://user:hunter2@redis.internal:6379 failed po_token=abc123"

    service = YoutubeDownloadService(
        session=db_test,
        download_client=FakeDownloadClient(raise_exc=RuntimeError(secret_message)),
    )
    result = service.download_assets(asset_ids=[youtube.asset_item_id])[0]

    assert result.status == "failed"
    job_log = (
        db_test.query(AssetItemJobLogModel)
        .filter_by(asset_item_id=youtube.asset_item_id)
        .one()
    )
    assert job_log.kind == "youtube_download"
    assert job_log.status == "failed"
    assert job_log.source == "manual"
    assert "hunter2" not in job_log.detail["error"]
    assert "abc123" not in job_log.detail["error"]
    assert job_log.detail["retry_count"] == 1


async def test_youtube_download_service_disables_permanent_failure(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    youtube = await _persist_download_youtube_asset(db_test)

    service = YoutubeDownloadService(
        session=db_test,
        download_client=FakeDownloadClient(
            raise_exc=YoutubeDownloadError(
                "ERROR: Private video",
                kind=YoutubeDownloadFailureKind.PERMANENT,
            )
        ),
    )
    result = service.download_assets(asset_ids=[youtube.asset_item_id])[0]

    db_test.refresh(youtube)
    assert result.status == "failed"
    assert youtube.download_status == YoutubeDownloadStatus.FAILED
    assert youtube.download_error == "ERROR: Private video"
    assert youtube.download_disabled_at is not None
    assert youtube.download_disabled_reason == "permanent"
    assert youtube.download_retry_count == 0
    assert youtube.download_attempted_at is None


async def test_youtube_download_service_treats_queued_as_new_candidate(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    queued = await _persist_download_youtube_asset(
        db_test,
        download_status=YoutubeDownloadStatus.QUEUED,
        video_id="queued12345",
    )
    failed = await _persist_download_youtube_asset(
        db_test,
        download_status=YoutubeDownloadStatus.FAILED,
        video_id="failed12345",
    )
    client = FakeDownloadClient()

    service = YoutubeDownloadService(session=db_test, download_client=client)
    results = service.download_assets(mode="new")

    db_test.refresh(queued)
    db_test.refresh(failed)
    assert [result.asset_id for result in results] == [queued.asset_item_id]
    assert queued.download_status == YoutubeDownloadStatus.DOWNLOADED
    assert failed.download_status == YoutubeDownloadStatus.FAILED


async def test_youtube_download_service_deletes_downloaded_media(
    db_test,
    configure_upload_dirs,
):
    audio_path = configure_upload_dirs / "assets" / "youtube" / "audio.m4a"
    video_path = configure_upload_dirs / "assets" / "youtube" / "video.mp4"
    audio_path.parent.mkdir(parents=True, exist_ok=True)
    audio_path.write_bytes(b"audio")
    video_path.write_bytes(b"video")

    youtube = await _persist_download_youtube_asset(
        db_test,
        download_requested=True,
        download_status=YoutubeDownloadStatus.DOWNLOADED,
    )
    youtube.download_audio_storage_path = "assets/youtube/audio.m4a"
    youtube.download_video_storage_path = "assets/youtube/video.mp4"
    youtube.download_audio_size_bytes = len(b"audio")
    youtube.download_video_size_bytes = len(b"video")
    youtube.download_started_at = datetime.now(timezone.utc)
    youtube.download_finished_at = datetime.now(timezone.utc)
    youtube.download_task_log_id = 123
    youtube.download_arq_job_id = "job-123"
    youtube.download_progress_percent = 100.0
    youtube.download_progress_stage = "video"
    youtube.download_progress_updated_at = datetime.now(timezone.utc)
    db_test.commit()

    service = YoutubeDownloadService(session=db_test)
    result = service.delete_download(youtube.asset_item_id)

    db_test.refresh(youtube)
    assert result.status == "deleted"
    assert result.file_deleted is True
    assert audio_path.exists() is False
    assert video_path.exists() is False
    assert youtube.download_requested is False
    assert youtube.download_status == YoutubeDownloadStatus.NONE
    assert youtube.download_audio_storage_path is None
    assert youtube.download_video_storage_path is None
    assert youtube.download_audio_size_bytes == 0
    assert youtube.download_video_size_bytes == 0
    assert youtube.download_progress_percent is None
    assert youtube.download_progress_stage is None
    assert youtube.download_progress_updated_at is None
    assert youtube.download_started_at is None
    assert youtube.download_finished_at is None
    assert youtube.download_task_log_id is None
    assert youtube.download_arq_job_id is None


async def test_youtube_download_service_delete_is_idempotent_when_file_missing(
    db_test,
    configure_upload_dirs,
):
    youtube = await _persist_download_youtube_asset(
        db_test,
        download_requested=True,
        download_status=YoutubeDownloadStatus.DOWNLOADED,
    )
    youtube.download_storage_path = "assets/youtube/missing.mp4"
    youtube.download_size_bytes = 10
    db_test.commit()

    service = YoutubeDownloadService(session=db_test)
    result = service.delete_download(youtube.asset_item_id)

    db_test.refresh(youtube)
    assert result.status == "deleted"
    assert result.file_deleted is False
    assert youtube.download_storage_path is None
    assert youtube.download_size_bytes == 0
    assert youtube.download_requested is False
    assert youtube.download_status == YoutubeDownloadStatus.NONE


async def test_youtube_download_service_reports_file_delete_error_without_resetting_state(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    download_path = configure_upload_dirs / "assets" / "youtube" / "locked.mp4"
    download_path.parent.mkdir(parents=True, exist_ok=True)
    download_path.write_bytes(b"locked")

    youtube = await _persist_download_youtube_asset(
        db_test,
        download_requested=True,
        download_status=YoutubeDownloadStatus.DOWNLOADED,
    )
    youtube.download_storage_path = "assets/youtube/locked.mp4"
    youtube.download_size_bytes = len(b"locked")
    db_test.commit()

    def fake_unlink(self):
        raise PermissionError("file is locked")

    monkeypatch.setattr(Path, "unlink", fake_unlink)
    monkeypatch.setattr(
        "fast_domain.assets.services.file_delete.time.sleep",
        lambda delay: None,
    )

    service = YoutubeDownloadService(session=db_test)
    result = service.delete_download(youtube.asset_item_id)

    db_test.refresh(youtube)
    assert result.status == "failed_file_delete"
    assert "could not be deleted" in result.message
    assert download_path.exists() is True
    assert youtube.download_requested is True
    assert youtube.download_status == YoutubeDownloadStatus.DOWNLOADED
    assert youtube.download_storage_path == "assets/youtube/locked.mp4"
    assert youtube.download_size_bytes == len(b"locked")


async def test_youtube_download_service_retries_transient_file_delete_lock(
    db_test,
    configure_upload_dirs,
    monkeypatch,
):
    download_path = configure_upload_dirs / "assets" / "youtube" / "locked.mp4"
    download_path.parent.mkdir(parents=True, exist_ok=True)
    download_path.write_bytes(b"locked")

    youtube = await _persist_download_youtube_asset(
        db_test,
        download_requested=True,
        download_status=YoutubeDownloadStatus.DOWNLOADED,
    )
    youtube.download_storage_path = "assets/youtube/locked.mp4"
    youtube.download_size_bytes = len(b"locked")
    db_test.commit()

    attempts = stub_locked_unlink(
        monkeypatch,
        download_path,
        failures=2,
        message="file is temporarily locked",
    )
    monkeypatch.setattr(
        "fast_domain.assets.services.file_delete.time.sleep",
        lambda delay: None,
    )

    service = YoutubeDownloadService(session=db_test)
    result = service.delete_download(youtube.asset_item_id)

    db_test.refresh(youtube)
    assert result.status == "deleted"
    assert result.file_deleted is True
    assert len(attempts) == 2
    assert download_path.exists() is False
    assert youtube.download_requested is False
    assert youtube.download_status == YoutubeDownloadStatus.NONE
    assert youtube.download_storage_path is None
    assert youtube.download_size_bytes == 0


async def test_youtube_download_service_refuses_active_lifecycle_states(
    db_test,
    configure_upload_dirs,
):
    queued = await _persist_download_youtube_asset(
        db_test,
        download_status=YoutubeDownloadStatus.QUEUED,
        video_id="queueddel01",
    )
    processing = await _persist_download_youtube_asset(
        db_test,
        download_status=YoutubeDownloadStatus.PROCESSING,
        video_id="processdel1",
    )
    manual = await _persist_download_youtube_asset(
        db_test,
        download_status=YoutubeDownloadStatus.MANUAL,
        video_id="manualdel01",
    )

    service = YoutubeDownloadService(session=db_test)

    assert service.delete_download(queued.asset_item_id).status == "skipped_queued"
    assert service.delete_download(processing.asset_item_id).status == "skipped_processing"
    assert service.delete_download(manual.asset_item_id).status == "skipped_manual"


async def test_youtube_download_service_batch_statement_count_is_bounded(
    db_test,
    configure_upload_dirs,
    monkeypatch,
    statement_counter,
):
    """A multi-item batch must not re-SELECT (plus the `asset_item` `selectin`
    load) on every later item's commit, and per-item progress writes must not
    multiply that cost further (fast-domain#354).
    """
    items = 5
    for i in range(items):
        await _persist_download_youtube_asset(db_test, video_id=f"batchvid{i:03d}")

    clock_state = {"now": 0.0}

    def fake_clock() -> float:
        return clock_state["now"]

    writes_per_item = 5

    class ProgressEmittingDownloadClient:
        def download(self, youtube, *, mode, output_dir, on_progress=None):
            output_dir.mkdir(parents=True, exist_ok=True)
            # Several progress events per item, each crossing both the
            # interval floor and the percent-delta threshold, so every one
            # is actually written.
            for percent in (10.0, 30.0, 50.0, 70.0, 90.0):
                if on_progress is not None:
                    on_progress(percent, "audio")
                clock_state["now"] += 5.1
            path = output_dir / "audio.m4a"
            path.write_bytes(b"audio bytes")
            return YoutubeDownloadClientResult(audio_path=path)

    service = YoutubeDownloadService(
        session=db_test,
        download_client=ProgressEmittingDownloadClient(),
        progress_clock=fake_clock,
    )

    # Start from an empty identity map, as a worker's fresh session does.
    # Otherwise the setup rows linger until garbage collection runs, and
    # whether they do depends on earlier tests: lingering rows add refresh
    # SELECTs, so the count changed with test order.
    db_test.expunge_all()
    engine = db_test.bind
    with statement_counter(engine) as counter:
        results = service.download_assets(mode="new", limit=items)

    assert len(results) == items
    assert all(result.status == "downloaded" for result in results)
    # Bounded and linear in `items`: a batch's per-item processing (and its
    # progress writes) must not re-SELECT the rest of the still-pending
    # batch, and progress writes are plain UPDATEs that touch no ORM
    # attribute, so they add exactly one statement per write instead of
    # reloading the row (plus its `selectin` relationship) beforehand. A
    # reload-on-every-write regression would add roughly 2 extra statements
    # per write (and, pre-fix, per later item in the batch too), which this
    # bound has no room for.
    assert counter.count <= 3 + 7 * items + writes_per_item * items
