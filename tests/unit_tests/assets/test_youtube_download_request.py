import pytest

from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    YoutubeDownloadMode,
    YoutubeDownloadStatus,
)
from fast_domain.assets.services.youtube_download_request import (
    apply_youtube_download_request,
    clear_youtube_download_queue_state,
    ensure_youtube_download_cancellable,
    ensure_youtube_download_deletable,
    ensure_youtube_download_requestable,
    mark_youtube_download_failed,
    youtube_download_blocking_state,
)
from fast_domain.exceptions import ConflictError


def _make_youtube(**overrides) -> AssetItemYoutubeModel:
    defaults = dict(
        asset_item_id=1,
        video_id="abc123xyz00",
        youtube_url="https://www.youtube.com/watch?v=abc123xyz00",
        download_status=YoutubeDownloadStatus.NONE,
    )
    defaults.update(overrides)
    return AssetItemYoutubeModel(**defaults)


@pytest.mark.parametrize(
    "status",
    [YoutubeDownloadStatus.QUEUED, YoutubeDownloadStatus.PROCESSING],
)
def test_ensure_youtube_download_requestable_rejects_queued_or_processing(status):
    youtube = _make_youtube(download_status=status)

    with pytest.raises(ConflictError, match="already queued or processing"):
        ensure_youtube_download_requestable(youtube)


def test_ensure_youtube_download_requestable_rejects_manual():
    youtube = _make_youtube(download_status=YoutubeDownloadStatus.MANUAL)

    with pytest.raises(ConflictError, match="manual"):
        ensure_youtube_download_requestable(youtube)


@pytest.mark.parametrize(
    "status",
    [
        YoutubeDownloadStatus.NONE,
        YoutubeDownloadStatus.DOWNLOADED,
        YoutubeDownloadStatus.FAILED,
    ],
)
def test_ensure_youtube_download_requestable_allows_other_statuses(status):
    youtube = _make_youtube(download_status=status)

    ensure_youtube_download_requestable(youtube)


def test_apply_youtube_download_request_sets_requested_state():
    youtube = _make_youtube(
        download_status=YoutubeDownloadStatus.FAILED,
        download_error="previous failure",
        download_task_log_id=123,
        download_arq_job_id="job-old",
        download_progress_percent=55.0,
        download_progress_stage="video",
    )

    apply_youtube_download_request(youtube, download_mode=YoutubeDownloadMode.AUDIO_ONLY)

    assert youtube.download_requested is True
    assert youtube.download_mode == YoutubeDownloadMode.AUDIO_ONLY
    assert youtube.download_status == YoutubeDownloadStatus.NONE
    assert youtube.download_requested_at is not None
    assert youtube.download_started_at is None
    assert youtube.download_finished_at is None
    assert youtube.download_error == ""
    assert youtube.download_task_log_id is None
    assert youtube.download_arq_job_id is None
    assert youtube.download_progress_percent is None
    assert youtube.download_progress_stage is None
    assert youtube.download_progress_updated_at is None


def test_apply_youtube_download_request_keeps_existing_mode_when_not_given():
    youtube = _make_youtube(download_mode=YoutubeDownloadMode.VIDEO_ONLY)

    apply_youtube_download_request(youtube, download_mode=None)

    assert youtube.download_mode == YoutubeDownloadMode.VIDEO_ONLY


def test_ensure_youtube_download_cancellable_rejects_processing():
    youtube = _make_youtube(download_status=YoutubeDownloadStatus.PROCESSING)

    with pytest.raises(ConflictError, match="cannot be cancelled"):
        ensure_youtube_download_cancellable(youtube)


@pytest.mark.parametrize(
    "status",
    [YoutubeDownloadStatus.NONE, YoutubeDownloadStatus.QUEUED],
)
def test_ensure_youtube_download_cancellable_allows_other_statuses(status):
    youtube = _make_youtube(download_status=status)

    ensure_youtube_download_cancellable(youtube)


def test_clear_youtube_download_queue_state_resets_job_bookkeeping():
    youtube = _make_youtube(
        download_status=YoutubeDownloadStatus.QUEUED,
        download_task_log_id=123,
        download_arq_job_id="job-1",
        download_error="stale",
        download_progress_percent=10.0,
        download_progress_stage="audio",
    )

    clear_youtube_download_queue_state(youtube)

    assert youtube.download_status == YoutubeDownloadStatus.NONE
    assert youtube.download_task_log_id is None
    assert youtube.download_arq_job_id is None
    assert youtube.download_started_at is None
    assert youtube.download_finished_at is None
    assert youtube.download_error == ""
    assert youtube.download_progress_percent is None
    assert youtube.download_progress_stage is None
    assert youtube.download_progress_updated_at is None


@pytest.mark.parametrize(
    "status,message",
    [
        (YoutubeDownloadStatus.PROCESSING, "cannot be deleted"),
        (YoutubeDownloadStatus.QUEUED, "cancelled before deletion"),
        (YoutubeDownloadStatus.MANUAL, "cannot be deleted through this endpoint"),
    ],
)
def test_ensure_youtube_download_deletable_rejects_conflicting_statuses(status, message):
    youtube = _make_youtube(download_status=status)

    with pytest.raises(ConflictError, match=message):
        ensure_youtube_download_deletable(youtube)


@pytest.mark.parametrize(
    "status",
    [
        YoutubeDownloadStatus.NONE,
        YoutubeDownloadStatus.DOWNLOADED,
        YoutubeDownloadStatus.FAILED,
    ],
)
def test_ensure_youtube_download_deletable_allows_other_statuses(status):
    youtube = _make_youtube(download_status=status)

    ensure_youtube_download_deletable(youtube)


@pytest.mark.parametrize(
    "status,state",
    [
        (YoutubeDownloadStatus.PROCESSING, "processing"),
        (YoutubeDownloadStatus.QUEUED, "queued"),
        (YoutubeDownloadStatus.MANUAL, "manual"),
    ],
)
def test_youtube_download_blocking_state_reports_blocking_statuses(status, state):
    youtube = _make_youtube(download_status=status)

    assert youtube_download_blocking_state(youtube) == state


@pytest.mark.parametrize(
    "status",
    [
        YoutubeDownloadStatus.NONE,
        YoutubeDownloadStatus.DOWNLOADED,
        YoutubeDownloadStatus.FAILED,
    ],
)
def test_youtube_download_blocking_state_returns_none_for_other_statuses(status):
    youtube = _make_youtube(download_status=status)

    assert youtube_download_blocking_state(youtube) is None


def test_mark_youtube_download_failed_with_retry_bookkeeping():
    youtube = _make_youtube(
        download_status=YoutubeDownloadStatus.PROCESSING,
        download_progress_percent=55.0,
        download_progress_stage="video",
        download_retry_count=0,
    )

    mark_youtube_download_failed(youtube, "boom", count_retry=True)

    assert youtube.download_status == YoutubeDownloadStatus.FAILED
    assert youtube.download_error == "boom"
    assert youtube.download_finished_at is not None
    assert youtube.download_progress_percent is None
    assert youtube.download_progress_stage is None
    assert youtube.download_progress_updated_at is None
    assert youtube.download_attempted_at is not None
    assert youtube.download_retry_count == 1
    assert youtube.download_disabled_at is None


def test_mark_youtube_download_failed_permanent_disables_instead_of_retrying():
    youtube = _make_youtube(
        download_status=YoutubeDownloadStatus.PROCESSING,
        download_retry_count=3,
        download_attempted_at=None,
    )

    mark_youtube_download_failed(youtube, "private video", count_retry=True, permanent=True)

    assert youtube.download_status == YoutubeDownloadStatus.FAILED
    assert youtube.download_disabled_at is not None
    assert youtube.download_disabled_reason == "permanent"
    # Retry bookkeeping is skipped entirely for a permanent failure: neither
    # reset nor incremented.
    assert youtube.download_attempted_at is None
    assert youtube.download_retry_count == 3


def test_mark_youtube_download_failed_without_retry_bookkeeping_still_resets_progress():
    youtube = _make_youtube(
        download_status=YoutubeDownloadStatus.QUEUED,
        download_progress_percent=10.0,
        download_progress_stage="audio",
        download_retry_count=2,
        download_attempted_at=None,
    )

    mark_youtube_download_failed(youtube, "enqueue failed", count_retry=False)

    assert youtube.download_status == YoutubeDownloadStatus.FAILED
    assert youtube.download_error == "enqueue failed"
    assert youtube.download_finished_at is not None
    assert youtube.download_progress_percent is None
    assert youtube.download_progress_stage is None
    assert youtube.download_progress_updated_at is None
    # count_retry=False means retry bookkeeping is left untouched.
    assert youtube.download_attempted_at is None
    assert youtube.download_retry_count == 2
