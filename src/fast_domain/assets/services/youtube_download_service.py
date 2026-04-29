"""YouTube media download service."""

from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session, joinedload

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    YoutubeDownloadMode,
    YoutubeDownloadStatus,
)
from fast_domain.assets.repositories.asset_item import SyncAssetItemRepository
from fast_domain.assets.services.retry_policy import (
    apply_failed_retry_filters,
    build_failed_retry_policy,
    mark_retry_failure,
    mark_retry_success,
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
        command = [
            cfg.youtube_download_ytdlp_binary,
            "--no-playlist",
            "-f",
            cfg.youtube_download_audio_format,
            "-x",
            "--audio-format",
            cfg.youtube_download_audio_ext,
            "-o",
            str(temp_dir / "audio.%(ext)s"),
            youtube_url,
        ]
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
        command = [
            cfg.youtube_download_ytdlp_binary,
            "--no-playlist",
            "-f",
            format_selector,
            "-o",
            str(temp_dir / f"{prefix}.%(ext)s"),
        ]
        if merge and cfg.youtube_download_container:
            command.extend(["--merge-output-format", cfg.youtube_download_container])
        command.append(youtube_url)
        return self._run_and_find_output(command, temp_dir=temp_dir, prefix=prefix)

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
            stderr = (exc.stderr or "").strip()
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
        asset = self.asset_repo.get_by_id(youtube_asset_id)
        if asset is None or asset.type != AssetType.YOUTUBE or asset.youtube is None:
            return YoutubeDownloadResult(youtube_asset_id, "not_found")
        return self._download_model(asset.youtube, force=force)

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
        if not fast_domain_config.assets.youtube_download_enabled:
            return YoutubeDownloadResult(asset_id, "skipped_disabled")

        try:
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
            youtube.downloaded_at = datetime.now(timezone.utc)
            youtube.download_error = ""
            mark_retry_success(
                youtube,
                attempted_at_attr="download_attempted_at",
                retry_count_attr="download_retry_count",
            )
            self.session.commit()
            self._delete_replaced_files(old_paths, self._current_paths(youtube))
            return YoutubeDownloadResult(asset_id, "downloaded")
        except Exception as exc:
            logger.error("YouTube download failed for asset %d: %s", asset_id, exc)
            try:
                youtube.download_status = YoutubeDownloadStatus.FAILED
                youtube.download_error = str(exc)
                mark_retry_failure(
                    youtube,
                    attempted_at_attr="download_attempted_at",
                    retry_count_attr="download_retry_count",
                )
                self.session.commit()
            except Exception:
                self.session.rollback()
            return YoutubeDownloadResult(asset_id, "failed", str(exc))

    def _query_by_asset_ids(self, asset_ids: list[int]) -> list[AssetItemYoutubeModel]:
        return (
            self.session.query(AssetItemYoutubeModel)
            .options(joinedload(AssetItemYoutubeModel.asset_item))
            .filter(AssetItemYoutubeModel.asset_item_id.in_(asset_ids))
            .all()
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
        query = (
            self.session.query(AssetItemYoutubeModel)
            .options(joinedload(AssetItemYoutubeModel.asset_item))
            .filter(AssetItemYoutubeModel.download_requested.is_(True))
        )

        if mode == "new":
            query = query.filter(
                AssetItemYoutubeModel.download_status == YoutubeDownloadStatus.NONE
            )
        elif mode == "failed":
            query = query.filter(
                AssetItemYoutubeModel.download_status == YoutubeDownloadStatus.FAILED
            )
            policy = build_failed_retry_policy(
                retry_after_days=retry_after_days,
                max_retries=max_retries,
                force=force,
            )
            query = apply_failed_retry_filters(
                query,
                attempted_at_column=AssetItemYoutubeModel.download_attempted_at,
                retry_count_column=AssetItemYoutubeModel.download_retry_count,
                disabled_at_column=AssetItemYoutubeModel.download_disabled_at,
                policy=policy,
            )
        elif mode == "all":
            query = query.filter(
                AssetItemYoutubeModel.download_status != YoutubeDownloadStatus.MANUAL
            )
        else:
            raise ValueError("Invalid mode: %s. Must be one of: new, failed, all" % mode)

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

        from fast_domain.files import file_upload_service

        group_dir = fast_domain_config.files.resolve_upload_group_path(
            fast_domain_config.data_path,
            upload_kind="asset",
            group="youtube",
        )
        if group_dir is None:
            raise ValueError("Asset upload path is not configured")

        safe_filename = file_upload_service.generate_safe_filename(
            f"{prefix}_{youtube.video_id}{path.suffix}",
            "assets_youtube",
        )
        target = Path(group_dir) / safe_filename
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), target)
        return file_upload_service.get_relative_path(target), size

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
