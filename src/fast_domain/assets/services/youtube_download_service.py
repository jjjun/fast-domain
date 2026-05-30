"""YouTube media download service."""

from __future__ import annotations

import logging
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    YoutubeDownloadMode,
    YoutubeDownloadStatus,
)
from fast_domain.assets.repositories.asset_item import SyncAssetItemRepository
from fast_domain.assets.services.candidate_query import apply_retryable_mode_filters
from fast_domain.assets.services.file_delete import (
    DEFAULT_FILE_DELETE_RETRY_ATTEMPTS,
    DEFAULT_FILE_DELETE_RETRY_DELAY_SECONDS,
    unlink_with_retry,
)
from fast_domain.assets.services.retry_policy import (
    mark_retry_failure,
    mark_retry_success,
)
from fast_domain.assets.services.storage_helpers import save_or_overwrite_asset_file
from fast_domain.assets.services.sync_item_persistence import (
    commit_and_return,
    rollback_mark_failure_and_return,
)
from fast_domain.config import config as fast_domain_config

logger = logging.getLogger(__name__)


@dataclass
class YoutubeDownloadClientResult:
    """Absolute paths produced by a download client."""

    download_path: Path | None = None
    audio_path: Path | None = None
    video_path: Path | None = None


@dataclass
class StoredYoutubeDownload:
    """Relative storage paths and sizes stored on the YouTube detail row."""

    download_storage_path: str | None = None
    download_audio_storage_path: str | None = None
    download_video_storage_path: str | None = None
    download_size_bytes: int = 0
    download_audio_size_bytes: int = 0
    download_video_size_bytes: int = 0


class YoutubeDownloadResult:
    """Result of a single YouTube download attempt."""

    def __init__(self, asset_id: int, status: str, message: str = ""):
        self.asset_id = asset_id
        self.status = status
        self.message = message


@dataclass
class YoutubeDownloadDeleteResult:
    """Result of deleting downloaded media owned by a YouTube asset."""

    asset_id: int
    status: str
    message: str = ""
    file_deleted: bool = False


class YoutubeDownloadFileDeletionError(RuntimeError):
    """Raised when a downloaded media file cannot be physically deleted."""

    def __init__(self, storage_path: str, message: str):
        self.storage_path = storage_path
        super().__init__(message)


class YoutubeDlpDownloadClient:
    """Small wrapper around the yt-dlp executable."""

    def download(
        self,
        youtube: AssetItemYoutubeModel,
        *,
        mode: YoutubeDownloadMode,
        output_dir: Path,
    ) -> YoutubeDownloadClientResult:
        output_dir.mkdir(parents=True, exist_ok=True)
        if mode == YoutubeDownloadMode.NORMAL:
            return YoutubeDownloadClientResult(
                download_path=self._run_single(
                    youtube.youtube_url,
                    temp_dir=output_dir,
                    prefix="download",
                    format_selector=fast_domain_config.assets.youtube_download_normal_format,
                    merge=True,
                )
            )
        if mode == YoutubeDownloadMode.AUDIO_ONLY:
            return YoutubeDownloadClientResult(
                audio_path=self._run_audio(youtube.youtube_url, temp_dir=output_dir)
            )
        if mode == YoutubeDownloadMode.VIDEO_ONLY:
            return YoutubeDownloadClientResult(
                video_path=self._run_single(
                    youtube.youtube_url,
                    temp_dir=output_dir,
                    prefix="video",
                    format_selector=fast_domain_config.assets.youtube_download_video_format,
                    merge=False,
                )
            )
        if mode == YoutubeDownloadMode.SPLIT_AV:
            return YoutubeDownloadClientResult(
                audio_path=self._run_audio(youtube.youtube_url, temp_dir=output_dir),
                video_path=self._run_single(
                    youtube.youtube_url,
                    temp_dir=output_dir,
                    prefix="video",
                    format_selector=fast_domain_config.assets.youtube_download_video_format,
                    merge=False,
                ),
            )
        raise ValueError(f"Unsupported YouTube download mode: {mode}")

    def _run_audio(self, youtube_url: str, *, temp_dir: Path) -> Path:
        cfg = fast_domain_config.assets
        command = self._build_ytdlp_command(
            youtube_url,
            format_selector=cfg.youtube_download_audio_format,
            output_template=str(temp_dir / "audio.%(ext)s"),
            extra_args=["-x", "--audio-format", cfg.youtube_download_audio_ext],
        )
        return self._run_and_find_output(command, temp_dir=temp_dir, prefix="audio")

    def _run_single(
        self,
        youtube_url: str,
        *,
        temp_dir: Path,
        prefix: str,
        format_selector: str,
        merge: bool,
    ) -> Path:
        cfg = fast_domain_config.assets
        extra_args: list[str] = []
        if merge and cfg.youtube_download_container:
            extra_args.extend(["--merge-output-format", cfg.youtube_download_container])
        command = self._build_ytdlp_command(
            youtube_url,
            format_selector=format_selector,
            output_template=str(temp_dir / f"{prefix}.%(ext)s"),
            extra_args=extra_args,
        )
        return self._run_and_find_output(command, temp_dir=temp_dir, prefix=prefix)

    @staticmethod
    def _build_ytdlp_command(
        youtube_url: str,
        *,
        format_selector: str,
        output_template: str,
        extra_args: list[str] | None = None,
    ) -> list[str]:
        cfg = fast_domain_config.assets
        command = [
            cfg.youtube_download_ytdlp_binary,
            "--no-playlist",
            "-f",
            format_selector,
            "-o",
            output_template,
        ]
        max_size = cfg.youtube_download_max_file_size_bytes
        if max_size is not None:
            command.extend(["--max-filesize", str(max_size)])
        command.extend(extra_args or [])
        command.extend(["--", youtube_url])
        return command

    def _run_and_find_output(
        self,
        command: list[str],
        *,
        temp_dir: Path,
        prefix: str,
    ) -> Path:
        cfg = fast_domain_config.assets
        try:
            subprocess.run(
                command,
                check=True,
                capture_output=True,
                text=True,
                timeout=cfg.youtube_download_timeout_seconds,
            )
        except FileNotFoundError as exc:
            raise RuntimeError(
                f"yt-dlp binary not found: {cfg.youtube_download_ytdlp_binary}"
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("yt-dlp download timed out") from exc
        except subprocess.CalledProcessError as exc:
            stderr = sanitize_download_error(exc.stderr)
            raise RuntimeError(stderr or "yt-dlp download failed") from exc

        candidates = [
            path
            for path in temp_dir.glob(f"{prefix}.*")
            if path.is_file()
            and not path.name.endswith((".part", ".ytdl", ".temp"))
            and not path.name.endswith(".json")
        ]
        if not candidates:
            raise RuntimeError("yt-dlp did not produce an output file")
        return max(candidates, key=lambda path: path.stat().st_size)


class YoutubeDownloadService:
    """Download YouTube asset media and store it as files owned by the asset."""

    def __init__(
        self,
        session: Session,
        *,
        download_client: YoutubeDlpDownloadClient | None = None,
        upload_root: Path | None = None,
    ):
        self.session = session
        self.asset_repo = SyncAssetItemRepository(AssetItemModel, session=session)
        self.download_client = download_client or YoutubeDlpDownloadClient()
        self.upload_root = (
            upload_root
            if upload_root is not None
            else Path(
                fast_domain_config.files.resolve_upload_path(
                    fast_domain_config.data_path
                )
                or "."
            )
        )

    def download_asset(
        self,
        youtube_asset_id: int,
        *,
        force: bool = False,
    ) -> YoutubeDownloadResult:
        asset = self.asset_repo.get_by_id(
            youtube_asset_id,
            options=SyncAssetItemRepository.type_detail_load_options(AssetType.YOUTUBE),
        )
        if asset is None or asset.type != AssetType.YOUTUBE or asset.youtube is None:
            return YoutubeDownloadResult(youtube_asset_id, "not_found")
        return self._download_model(asset.youtube, force=force)

    def delete_download(self, youtube_asset_id: int) -> YoutubeDownloadDeleteResult:
        asset = self.asset_repo.get_by_id(
            youtube_asset_id,
            options=SyncAssetItemRepository.type_detail_load_options(AssetType.YOUTUBE),
        )
        if asset is None or asset.type != AssetType.YOUTUBE or asset.youtube is None:
            return YoutubeDownloadDeleteResult(youtube_asset_id, "not_found")
        return self._delete_download_model(asset.youtube)

    def delete_downloads(self, *, asset_ids: list[int]) -> list[YoutubeDownloadDeleteResult]:
        if not asset_ids:
            return []
        return [self.delete_download(asset_id) for asset_id in asset_ids]

    def download_assets(
        self,
        *,
        mode: str = "new",
        asset_ids: list[int] | None = None,
        limit: int | None = None,
        force: bool = False,
        retry_after_days: int | None = None,
        max_retries: int | None = None,
    ) -> list[YoutubeDownloadResult]:
        if asset_ids:
            youtube_models = self._query_by_asset_ids(asset_ids)
        else:
            youtube_models = self._query_download_candidates(
                mode=mode,
                limit=limit,
                force=force,
                retry_after_days=retry_after_days,
                max_retries=max_retries,
            )
        return [self._download_model(youtube, force=force) for youtube in youtube_models]

    def _download_model(
        self,
        youtube: AssetItemYoutubeModel,
        *,
        force: bool = False,
    ) -> YoutubeDownloadResult:
        asset_id = youtube.asset_item_id

        if not youtube.download_requested and not force:
            return YoutubeDownloadResult(asset_id, "skipped_not_requested")
        if youtube.download_status == YoutubeDownloadStatus.MANUAL and not force:
            return YoutubeDownloadResult(asset_id, "skipped_manual")
        if youtube.download_status == YoutubeDownloadStatus.PROCESSING and not force:
            return YoutubeDownloadResult(asset_id, "skipped_processing")
        if not fast_domain_config.assets.youtube_download_enabled:
            return YoutubeDownloadResult(asset_id, "skipped_disabled")

        try:
            self._mark_download_processing(youtube)
            mode = self._normalize_mode(youtube.download_mode)
            with tempfile.TemporaryDirectory(prefix="fast_domain_ytdlp_") as temp_dir_name:
                client_result = self.download_client.download(
                    youtube,
                    mode=mode,
                    output_dir=Path(temp_dir_name),
                )
                stored = self._store_outputs(youtube, client_result)

            old_paths = self._current_paths(youtube)
            youtube.download_storage_path = stored.download_storage_path
            youtube.download_audio_storage_path = stored.download_audio_storage_path
            youtube.download_video_storage_path = stored.download_video_storage_path
            youtube.download_size_bytes = stored.download_size_bytes
            youtube.download_audio_size_bytes = stored.download_audio_size_bytes
            youtube.download_video_size_bytes = stored.download_video_size_bytes
            youtube.download_status = YoutubeDownloadStatus.DOWNLOADED
            finished_at = datetime.now(timezone.utc)
            youtube.downloaded_at = finished_at
            youtube.download_finished_at = finished_at
            youtube.download_error = ""
            mark_retry_success(
                youtube,
                attempted_at_attr="download_attempted_at",
                retry_count_attr="download_retry_count",
            )
            return commit_and_return(
                self.session,
                YoutubeDownloadResult(asset_id, "downloaded"),
                after_commit=lambda: self._delete_replaced_files(
                    old_paths,
                    self._current_paths(youtube),
                ),
            )
        except Exception as exc:
            return rollback_mark_failure_and_return(
                self.session,
                exc,
                logger=logger,
                log_message="YouTube download failed for asset %d: %s",
                log_args=(asset_id, exc),
                mark_failure=lambda error: self._mark_download_failed(youtube, error),
                result_factory=lambda error: YoutubeDownloadResult(
                    asset_id,
                    "failed",
                    sanitize_download_error(str(error)),
                ),
                rollback_before_mark=False,
            )

    def _delete_download_model(
        self,
        youtube: AssetItemYoutubeModel,
    ) -> YoutubeDownloadDeleteResult:
        asset_id = youtube.asset_item_id
        if youtube.download_status == YoutubeDownloadStatus.PROCESSING:
            return YoutubeDownloadDeleteResult(asset_id, "skipped_processing")
        if youtube.download_status == YoutubeDownloadStatus.QUEUED:
            return YoutubeDownloadDeleteResult(asset_id, "skipped_queued")
        if youtube.download_status == YoutubeDownloadStatus.MANUAL:
            return YoutubeDownloadDeleteResult(asset_id, "skipped_manual")

        try:
            file_deleted = delete_youtube_download_files(
                youtube,
                upload_root=self.upload_root,
            )
        except YoutubeDownloadFileDeletionError as exc:
            return YoutubeDownloadDeleteResult(
                asset_id,
                "failed_file_delete",
                str(exc),
            )
        reset_youtube_download_state(youtube)
        self.session.commit()
        return YoutubeDownloadDeleteResult(
            asset_id,
            "deleted",
            file_deleted=file_deleted,
        )

    def _query_by_asset_ids(self, asset_ids: list[int]) -> list[AssetItemYoutubeModel]:
        return (
            self.session.query(AssetItemYoutubeModel)
            .filter(AssetItemYoutubeModel.asset_item_id.in_(asset_ids))
            .all()
        )

    def _mark_download_processing(self, youtube: AssetItemYoutubeModel) -> None:
        youtube.download_status = YoutubeDownloadStatus.PROCESSING
        youtube.download_started_at = datetime.now(timezone.utc)
        youtube.download_finished_at = None
        youtube.download_error = ""
        self.session.commit()

    @staticmethod
    def _mark_download_failed(youtube: AssetItemYoutubeModel, exc: Exception) -> None:
        youtube.download_status = YoutubeDownloadStatus.FAILED
        youtube.download_error = sanitize_download_error(str(exc))
        youtube.download_finished_at = datetime.now(timezone.utc)
        mark_retry_failure(
            youtube,
            attempted_at_attr="download_attempted_at",
            retry_count_attr="download_retry_count",
        )

    def _query_download_candidates(
        self,
        *,
        mode: str,
        limit: int | None = None,
        force: bool = False,
        retry_after_days: int | None = None,
        max_retries: int | None = None,
    ) -> list[AssetItemYoutubeModel]:
        query = self.session.query(AssetItemYoutubeModel).filter(
            AssetItemYoutubeModel.download_requested.is_(True)
        )
        if mode == "new":
            query = query.filter(
                AssetItemYoutubeModel.download_status.in_(
                    [
                        YoutubeDownloadStatus.NONE,
                        YoutubeDownloadStatus.QUEUED,
                    ]
                )
            )
            if limit is not None:
                query = query.limit(limit)
            return query.all()

        query = apply_retryable_mode_filters(
            query,
            mode=mode,
            status_column=AssetItemYoutubeModel.download_status,
            new_status=YoutubeDownloadStatus.NONE,
            failed_statuses=YoutubeDownloadStatus.FAILED,
            attempted_at_column=AssetItemYoutubeModel.download_attempted_at,
            retry_count_column=AssetItemYoutubeModel.download_retry_count,
            disabled_at_column=AssetItemYoutubeModel.download_disabled_at,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
            force=force,
            all_excluded_statuses={YoutubeDownloadStatus.MANUAL},
            valid_modes={"new", "failed", "all"},
        )

        if limit is not None:
            query = query.limit(limit)
        return query.all()

    def _store_outputs(
        self,
        youtube: AssetItemYoutubeModel,
        client_result: YoutubeDownloadClientResult,
    ) -> StoredYoutubeDownload:
        download_path, download_size = self._store_one(
            youtube,
            client_result.download_path,
            prefix="yt_download",
        )
        audio_path, audio_size = self._store_one(
            youtube,
            client_result.audio_path,
            prefix="yt_audio",
        )
        video_path, video_size = self._store_one(
            youtube,
            client_result.video_path,
            prefix="yt_video",
        )
        return StoredYoutubeDownload(
            download_storage_path=download_path,
            download_audio_storage_path=audio_path,
            download_video_storage_path=video_path,
            download_size_bytes=download_size,
            download_audio_size_bytes=audio_size,
            download_video_size_bytes=video_size,
        )

    def _store_one(
        self,
        youtube: AssetItemYoutubeModel,
        path: Path | None,
        *,
        prefix: str,
    ) -> tuple[str | None, int]:
        if path is None:
            return None, 0

        max_size = fast_domain_config.assets.youtube_download_max_file_size_bytes
        size = path.stat().st_size
        if max_size is not None and size > max_size:
            raise ValueError("downloaded YouTube file exceeds max size")

        existing_paths = {
            "yt_download": youtube.download_storage_path,
            "yt_audio": youtube.download_audio_storage_path,
            "yt_video": youtube.download_video_storage_path,
        }
        storage_path, _ = save_or_overwrite_asset_file(
            existing_path=existing_paths.get(prefix),
            upload_root=self.upload_root,
            group="youtube",
            filename=f"{prefix}_{youtube.video_id}{path.suffix}",
            source_path=path,
        )
        return storage_path, size

    def _delete_replaced_files(self, old_paths: set[str], new_paths: set[str]) -> None:
        from fast_domain.files import file_upload_service

        for storage_path in old_paths - new_paths:
            file_upload_service.delete_file(storage_path)

    @staticmethod
    def _current_paths(youtube: AssetItemYoutubeModel) -> set[str]:
        return {
            path
            for path in [
                youtube.download_storage_path,
                youtube.download_audio_storage_path,
                youtube.download_video_storage_path,
            ]
            if path
        }

    @staticmethod
    def _normalize_mode(mode: YoutubeDownloadMode | str) -> YoutubeDownloadMode:
        if isinstance(mode, YoutubeDownloadMode):
            return mode
        return YoutubeDownloadMode(str(mode))


def sanitize_download_error(value: Any, *, max_length: int = 2048) -> str:
    """Normalize external tool errors before storing or returning them."""
    text = str(value or "")
    chars: list[str] = []
    previous_space = False
    for char in text:
        if char in "\r\n\t" or char == " ":
            if not previous_space:
                chars.append(" ")
                previous_space = True
            continue
        if ord(char) < 32 or ord(char) == 127:
            continue
        chars.append(char)
        previous_space = False
        if len(chars) >= max_length:
            break
    return "".join(chars).strip()


def reset_youtube_download_state(youtube: AssetItemYoutubeModel) -> None:
    """Clear downloaded media state while preserving metadata and preferred mode."""
    youtube.download_requested = False
    youtube.download_status = YoutubeDownloadStatus.NONE
    youtube.download_task_log_id = None
    youtube.download_arq_job_id = None
    youtube.download_storage_path = None
    youtube.download_audio_storage_path = None
    youtube.download_video_storage_path = None
    youtube.download_size_bytes = 0
    youtube.download_audio_size_bytes = 0
    youtube.download_video_size_bytes = 0
    youtube.downloaded_at = None
    youtube.download_requested_at = None
    youtube.download_started_at = None
    youtube.download_finished_at = None
    youtube.download_error = ""


def delete_youtube_download_files(
    youtube: AssetItemYoutubeModel,
    *,
    upload_root: Path | None = None,
    file_delete_retry_attempts: int = DEFAULT_FILE_DELETE_RETRY_ATTEMPTS,
    file_delete_retry_delay_seconds: float = DEFAULT_FILE_DELETE_RETRY_DELAY_SECONDS,
) -> bool:
    """Delete downloaded media files owned by a YouTube detail row."""
    root = (
        upload_root
        if upload_root is not None
        else Path(
            fast_domain_config.files.resolve_upload_path(
                fast_domain_config.data_path
            )
            or "."
        )
    )
    file_deleted = False
    for storage_path in {
        path
        for path in [
            youtube.download_storage_path,
            youtube.download_audio_storage_path,
            youtube.download_video_storage_path,
        ]
        if path
    }:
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
    if not storage_path:
        return False

    file_path = Path(storage_path)
    if not file_path.is_absolute():
        file_path = upload_root / storage_path

    try:
        resolved_root = upload_root.resolve()
        resolved_file = file_path.resolve()
        resolved_file.relative_to(resolved_root)
    except (OSError, ValueError):
        return False

    if not resolved_file.exists() or not resolved_file.is_file():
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
