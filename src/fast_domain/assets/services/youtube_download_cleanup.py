"""YouTube download state reset and owned-file cleanup helpers."""

from __future__ import annotations

from enum import Enum
from pathlib import Path

from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel
from fast_domain.assets.services.file_delete import (
    DEFAULT_FILE_DELETE_RETRY_ATTEMPTS,
    DEFAULT_FILE_DELETE_RETRY_DELAY_SECONDS,
    unlink_with_retry,
)
from fast_domain.assets.services.storage_helpers import default_upload_root
from fast_domain.assets.services.youtube_download_request import (
    clear_youtube_download_queue_state,
)
from fast_domain.config import config as fast_domain_config
from fast_domain.exceptions import ConflictError


class YoutubeDownloadFileDeletionError(ConflictError):
    """Raised when a downloaded media file cannot be physically deleted."""

    def __init__(self, storage_path: str, message: str):
        self.storage_path = storage_path
        super().__init__(message)


class YoutubeDownloadVariant(str, Enum):
    """Which downloaded media file to resolve for a YouTube asset."""

    DOWNLOAD = "download"
    AUDIO = "audio"
    VIDEO = "video"


_STORAGE_PATH_ATTR_BY_VARIANT = {
    YoutubeDownloadVariant.DOWNLOAD: "download_storage_path",
    YoutubeDownloadVariant.AUDIO: "download_audio_storage_path",
    YoutubeDownloadVariant.VIDEO: "download_video_storage_path",
}


def storage_path_for(
    youtube: AssetItemYoutubeModel, variant: YoutubeDownloadVariant
) -> str | None:
    """Return the stored file path for the requested download variant."""
    return getattr(youtube, _STORAGE_PATH_ATTR_BY_VARIANT[variant])


def reset_youtube_download_state(youtube: AssetItemYoutubeModel) -> None:
    """Clear downloaded media state while preserving metadata and preferred mode."""
    clear_youtube_download_queue_state(youtube)
    youtube.download_requested = False
    youtube.download_storage_path = None
    youtube.download_audio_storage_path = None
    youtube.download_video_storage_path = None
    youtube.download_size_bytes = 0
    youtube.download_audio_size_bytes = 0
    youtube.download_video_size_bytes = 0
    youtube.download_requested_at = None


def youtube_download_storage_paths(youtube: AssetItemYoutubeModel) -> set[str]:
    """Return the non-empty storage paths owned by a YouTube download."""
    return {
        path
        for path in [
            youtube.download_storage_path,
            youtube.download_audio_storage_path,
            youtube.download_video_storage_path,
        ]
        if path
    }


def delete_youtube_download_files(
    youtube: AssetItemYoutubeModel,
    *,
    upload_root: Path | None = None,
    file_delete_retry_attempts: int = DEFAULT_FILE_DELETE_RETRY_ATTEMPTS,
    file_delete_retry_delay_seconds: float = DEFAULT_FILE_DELETE_RETRY_DELAY_SECONDS,
) -> bool:
    """Delete downloaded media files owned by a YouTube detail row."""
    root = upload_root or default_upload_root(fast_domain_config)
    file_deleted = False
    for storage_path in youtube_download_storage_paths(youtube):
        if _delete_download_file(
            storage_path,
            upload_root=root,
            file_delete_retry_attempts=file_delete_retry_attempts,
            file_delete_retry_delay_seconds=file_delete_retry_delay_seconds,
        ):
            file_deleted = True
    return file_deleted


def _delete_download_file(
    storage_path: str,
    *,
    upload_root: Path,
    file_delete_retry_attempts: int = DEFAULT_FILE_DELETE_RETRY_ATTEMPTS,
    file_delete_retry_delay_seconds: float = DEFAULT_FILE_DELETE_RETRY_DELAY_SECONDS,
) -> bool:
    file_path = Path(storage_path)
    if not file_path.is_absolute():
        file_path = upload_root / storage_path
    try:
        resolved_file = file_path.resolve()
        resolved_file.relative_to(upload_root.resolve())
    except (OSError, ValueError):
        return False
    if not resolved_file.is_file():
        return False
    try:
        return unlink_with_retry(
            resolved_file,
            attempts=file_delete_retry_attempts,
            delay_seconds=file_delete_retry_delay_seconds,
        )
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise YoutubeDownloadFileDeletionError(
            storage_path,
            "Downloaded YouTube file could not be deleted because it is in use "
            "or the server process does not have permission to delete it",
        ) from exc
