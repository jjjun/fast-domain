"""YouTube download request lifecycle: conflict checks and state transitions.

Session-free, pure mutation over `AssetItemYoutubeModel`, following the
`youtube_download_cleanup` precedent. Callers own the session commit.
"""

from __future__ import annotations

from datetime import datetime, timezone

from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    YoutubeDownloadMode,
    YoutubeDownloadStatus,
)
from fast_domain.assets.services.youtube_download_progress import (
    reset_youtube_download_progress,
)
from fast_domain.exceptions import ConflictError


def ensure_youtube_download_requestable(youtube: AssetItemYoutubeModel) -> None:
    """Raise ConflictError if a download cannot be requested in the current state."""
    if youtube.download_status in {
        YoutubeDownloadStatus.QUEUED,
        YoutubeDownloadStatus.PROCESSING,
    }:
        raise ConflictError("YouTube download is already queued or processing")
    if youtube.download_status == YoutubeDownloadStatus.MANUAL:
        raise ConflictError(
            "YouTube download is set to manual; update the download status before requesting"
        )


def apply_youtube_download_request(
    youtube: AssetItemYoutubeModel,
    *,
    download_mode: YoutubeDownloadMode | None = None,
) -> None:
    """Mark a YouTube asset as requested and clear prior lifecycle state."""
    youtube.download_requested = True
    if download_mode is not None:
        youtube.download_mode = download_mode
    youtube.download_status = YoutubeDownloadStatus.NONE
    youtube.download_requested_at = datetime.now(timezone.utc)
    youtube.download_started_at = None
    youtube.download_finished_at = None
    youtube.download_error = ""
    youtube.download_task_log_id = None
    youtube.download_arq_job_id = None
    reset_youtube_download_progress(youtube)


def ensure_youtube_download_cancellable(youtube: AssetItemYoutubeModel) -> None:
    """Raise ConflictError if a queued download request cannot be cancelled."""
    if youtube.download_status == YoutubeDownloadStatus.PROCESSING:
        raise ConflictError(
            "YouTube download is already processing and cannot be cancelled"
        )


def clear_youtube_download_queue_state(youtube: AssetItemYoutubeModel) -> None:
    """Clear the queued job bookkeeping after a queued download is cancelled."""
    youtube.download_status = YoutubeDownloadStatus.NONE
    youtube.download_task_log_id = None
    youtube.download_arq_job_id = None
    youtube.download_started_at = None
    youtube.download_finished_at = None
    youtube.download_error = ""
    reset_youtube_download_progress(youtube)


def ensure_youtube_download_deletable(youtube: AssetItemYoutubeModel) -> None:
    """Raise ConflictError if downloaded media cannot be deleted in the current state."""
    if youtube.download_status == YoutubeDownloadStatus.PROCESSING:
        raise ConflictError(
            "YouTube download is already processing and cannot be deleted"
        )
    if youtube.download_status == YoutubeDownloadStatus.QUEUED:
        raise ConflictError("Queued YouTube download must be cancelled before deletion")
    if youtube.download_status == YoutubeDownloadStatus.MANUAL:
        raise ConflictError(
            "Manual YouTube download state cannot be deleted through this endpoint"
        )
