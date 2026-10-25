"""YouTube media download service."""

from __future__ import annotations

import logging
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import monotonic

from sqlalchemy import and_, or_, update
from sqlalchemy.orm import Session, lazyload

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    YoutubeDownloadMode,
    YoutubeDownloadStatus,
)
from fast_domain.assets.repositories.asset_item import SyncAssetItemRepository
from fast_domain.assets.services.asset_job_log_service import record_asset_job_outcome
from fast_domain.assets.services.candidate_query import (
    apply_retryable_mode_filters,
    find_soft_deleted_asset_ids,
)
from fast_domain.assets.services.retry_policy import mark_retry_success
from fast_domain.assets.services.retryable_kinds import RETRYABLE_KINDS, RetryableKind
from fast_domain.assets.services.storage_helpers import save_or_overwrite_asset_file
from fast_domain.assets.services.sync_item_persistence import (
    commit_and_return,
    rollback_mark_failure_and_return,
)
from fast_domain.assets.services.youtube_download_cleanup import (
    YoutubeDownloadFileDeletionError,
    delete_youtube_download_files,
    reset_youtube_download_state,
    youtube_download_storage_paths,
)
from fast_domain.assets.services.youtube_download_progress import (
    YoutubeDownloadProgressThrottle,
    reset_youtube_download_progress,
)
from fast_domain.assets.services.youtube_download_request import (
    mark_youtube_download_failed,
    youtube_download_blocking_state,
)
from fast_domain.assets.services.ytdlp_runtime import (
    build_ytdlp_client,
    ensure_po_token_provider_ready,
)
from fast_domain.config import config as fast_domain_config
from fast_domain.egress.proxy import ProxyRequiredError
from fast_domain.ytdlp import (
    DownloadError,
    DownloadFailureKind,
    DownloadMode,
    DownloadResult,
    YtdlpClient,
    sanitize_download_error,
)

logger = logging.getLogger(__name__)

# A `force=True` claim may steal a `processing` row once its lease looks
# abandoned, but only once. `split_av` runs two sequential yt-dlp subprocesses
# (audio then video), and only the audio stage may retry once with a fallback
# format selector. That allows up to three subprocess timeouts; the 4x bound
# leaves one timeout of headroom and keeps a forced retry from racing a worker
# that is still genuinely running (fast-domain#346).
_STALE_PROCESSING_TIMEOUT_MULTIPLIER = 4

# Statuses a claim may transition out of even without `force=True`. PROCESSING
# and MANUAL are deliberately excluded: PROCESSING because another worker may
# already be running it, MANUAL because it is operator-managed.
_CLAIMABLE_DOWNLOAD_STATUSES = (
    YoutubeDownloadStatus.NONE,
    YoutubeDownloadStatus.QUEUED,
    YoutubeDownloadStatus.DOWNLOADED,
    YoutubeDownloadStatus.FAILED,
)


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


class YoutubeDownloadService:
    """Download YouTube asset media and store it as files owned by the asset."""

    RETRYABLE_KIND = RETRYABLE_KINDS[RetryableKind.YOUTUBE_DOWNLOAD]

    def __init__(
        self,
        session: Session,
        *,
        download_client: YtdlpClient | None = None,
        upload_root: Path | None = None,
        progress_clock: Callable[[], float] | None = None,
    ):
        self.session = session
        self.asset_repo = SyncAssetItemRepository(AssetItemModel, session=session)
        self.download_client = download_client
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
        self._progress_clock = progress_clock or monotonic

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
        source: str = "manual",
    ) -> list[YoutubeDownloadResult]:
        explicit_asset_ids = list(asset_ids) if asset_ids else None
        if asset_ids:
            candidate_ids = list(asset_ids)
        else:
            candidate_ids = self._query_download_candidates(
                mode=mode,
                limit=limit,
                force=force,
                retry_after_days=retry_after_days,
                max_retries=max_retries,
            )
        results = []
        missing_asset_ids = []
        for asset_id in candidate_ids:
            result = self._download_model(asset_id, force=force, source=source)
            if result is not None:
                results.append(result)
            elif explicit_asset_ids is not None:
                missing_asset_ids.append(asset_id)
        deleted_asset_ids = (
            find_soft_deleted_asset_ids(self.session, missing_asset_ids, AssetType.YOUTUBE)
            if missing_asset_ids
            else set()
        )
        results.extend(
            YoutubeDownloadResult(asset_id, "skipped_deleted")
            for asset_id in missing_asset_ids
            if asset_id in deleted_asset_ids
        )
        results.extend(
            YoutubeDownloadResult(asset_id, "not_found")
            for asset_id in missing_asset_ids
            if asset_id not in deleted_asset_ids
        )
        return results

    def _load_download_candidate(self, asset_id: int) -> AssetItemYoutubeModel | None:
        """Load one candidate row fresh, skipping the unused `asset_item` eager load.

        Candidate ids are gathered up front and each row is (re)loaded here,
        right before it is processed, so a prior item's commit expiring the
        session cannot leave this item's ORM instance stale (fast-domain#354).
        """
        return (
            self.session.query(AssetItemYoutubeModel)
            .options(lazyload(AssetItemYoutubeModel.asset_item))
            .filter(AssetItemYoutubeModel.asset_item_id == asset_id)
            .join(AssetItemModel, AssetItemModel.id == AssetItemYoutubeModel.asset_item_id)
            .filter(AssetItemModel.deleted_at.is_(None))
            .one_or_none()
        )

    def _download_model(
        self,
        asset_id: int,
        *,
        force: bool = False,
        source: str = "manual",
    ) -> YoutubeDownloadResult | None:
        youtube = self._load_download_candidate(asset_id)
        if youtube is None:
            return None

        if not youtube.download_requested and not force:
            return YoutubeDownloadResult(asset_id, "skipped_not_requested")
        if youtube.download_status == YoutubeDownloadStatus.MANUAL and not force:
            return YoutubeDownloadResult(asset_id, "skipped_manual")
        if not fast_domain_config.assets.youtube_download_enabled:
            return YoutubeDownloadResult(asset_id, "skipped_disabled")

        if not self._claim_for_processing(youtube, force=force):
            self.session.refresh(youtube)
            if youtube.download_status == YoutubeDownloadStatus.MANUAL:
                return YoutubeDownloadResult(asset_id, "skipped_manual")
            return YoutubeDownloadResult(asset_id, "skipped_processing")

        try:
            mode = self._normalize_mode(youtube.download_mode)
            download_client = self.download_client
            if download_client is None:
                # Built per download so runtime config and egress changes apply.
                download_client = build_ytdlp_client()
                # Probed once per asset download, not once per yt-dlp invocation,
                # so `split_av` shares one probe (fast-domain#356).
                if fast_domain_config.assets.youtube_download_po_token_provider_enabled:
                    ensure_po_token_provider_ready()
            # yt-dlp writes into `<upload_root>/.tmp` instead of the system
            # temp directory so `_store_one`'s `shutil.move` into
            # `<upload_root>/assets/...` is a same-filesystem rename rather
            # than a copy across volumes (fast-domain#349).
            tmp_root = self.upload_root / ".tmp"
            tmp_root.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(
                dir=tmp_root, prefix="fast_domain_ytdlp_", ignore_cleanup_errors=True
            ) as temp_dir_name:
                client_result = download_client.download(
                    youtube.video_id,
                    mode=DownloadMode(mode.value),
                    output_dir=Path(temp_dir_name),
                    on_progress=self._make_progress_writer(youtube),
                )
                fallback_format = fast_domain_config.assets.youtube_download_fallback_format
                if (
                    fallback_format is not None
                    and fallback_format in client_result.format_selectors.values()
                ):
                    logger.info(
                        "YouTube download used fallback format for asset %d: %s",
                        asset_id,
                        client_result.format_selectors,
                    )
                stored = self._store_outputs(youtube, client_result)
            if Path(temp_dir_name).exists():
                logger.debug(
                    "Failed to clean up temporary yt-dlp directory for asset %d: %s",
                    asset_id,
                    temp_dir_name,
                )

            old_paths = self._current_paths(youtube)
            youtube.download_storage_path = stored.download_storage_path
            youtube.download_audio_storage_path = stored.download_audio_storage_path
            youtube.download_video_storage_path = stored.download_video_storage_path
            youtube.download_size_bytes = stored.download_size_bytes
            youtube.download_audio_size_bytes = stored.download_audio_size_bytes
            youtube.download_video_size_bytes = stored.download_video_size_bytes
            youtube.download_status = YoutubeDownloadStatus.DOWNLOADED
            finished_at = datetime.now(timezone.utc)
            youtube.download_finished_at = finished_at
            youtube.download_error = ""
            reset_youtube_download_progress(youtube)
            mark_retry_success(
                youtube,
                attempted_at_column=self.RETRYABLE_KIND.attempted_at_column,
                retry_count_column=self.RETRYABLE_KIND.retry_count_column,
            )
            record_asset_job_outcome(
                self.session,
                asset_item_id=asset_id,
                kind="youtube_download",
                status="succeeded",
                source=source,
                detail={
                    "download_mode": mode.value,
                    "download_size_bytes": stored.download_size_bytes,
                    "download_audio_size_bytes": stored.download_audio_size_bytes,
                    "download_video_size_bytes": stored.download_video_size_bytes,
                },
                task_log_id=youtube.download_task_log_id,
                started_at=youtube.download_started_at,
                finished_at=finished_at,
            )
            return commit_and_return(
                self.session,
                YoutubeDownloadResult(asset_id, "downloaded"),
                after_commit=lambda: self._delete_replaced_files(
                    old_paths,
                    self._current_paths(youtube),
                ),
            )
        except ProxyRequiredError:
            raise
        except Exception as exc:
            return rollback_mark_failure_and_return(
                self.session,
                exc,
                logger=logger,
                log_message="YouTube download failed for asset %d: %s",
                log_args=(asset_id, exc),
                mark_failure=lambda error: self._mark_download_failed(
                    youtube, error, source=source
                ),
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
        blocking_state = youtube_download_blocking_state(youtube)
        if blocking_state is not None:
            return YoutubeDownloadDeleteResult(asset_id, f"skipped_{blocking_state}")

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

    def _claim_for_processing(
        self,
        youtube: AssetItemYoutubeModel,
        *,
        force: bool = False,
    ) -> bool:
        """Atomically transition a candidate row to `processing`.

        Uses a single `UPDATE ... WHERE` statement instead of a read-then-write
        status check so two workers racing on the same row cannot both pass the
        check and both start yt-dlp on it (fast-domain#346). Returns whether this
        call won the claim; the caller must not touch yt-dlp when it did not.
        """
        status_condition = AssetItemYoutubeModel.download_status.in_(
            _CLAIMABLE_DOWNLOAD_STATUSES
        )
        if force:
            stale_cutoff = datetime.now(timezone.utc) - timedelta(
                seconds=fast_domain_config.assets.youtube_download_timeout_seconds
                * _STALE_PROCESSING_TIMEOUT_MULTIPLIER
            )
            status_condition = or_(
                status_condition,
                AssetItemYoutubeModel.download_status == YoutubeDownloadStatus.MANUAL,
                and_(
                    AssetItemYoutubeModel.download_status
                    == YoutubeDownloadStatus.PROCESSING,
                    AssetItemYoutubeModel.download_started_at < stale_cutoff,
                ),
            )

        result = self.session.execute(
            update(AssetItemYoutubeModel)
            .where(
                AssetItemYoutubeModel.id == youtube.id,
                status_condition,
            )
            .values(
                download_status=YoutubeDownloadStatus.PROCESSING,
                download_started_at=datetime.now(timezone.utc),
                download_finished_at=None,
                download_error="",
                download_progress_percent=None,
                download_progress_stage=None,
                download_progress_updated_at=None,
            )
        )
        self.session.commit()
        claimed = result.rowcount == 1
        if claimed:
            self.session.refresh(youtube)
        return claimed

    def _make_progress_writer(
        self, youtube: AssetItemYoutubeModel
    ) -> Callable[[float, str], None]:
        throttle = YoutubeDownloadProgressThrottle(clock=self._progress_clock)
        # Captured while `youtube` is still fresh (it was just claimed/refreshed)
        # so a write never has to read the ORM instance itself: any commit,
        # including a prior progress write's, expires it session-wide, and
        # touching an expired attribute would re-SELECT the row plus its
        # `selectin` relationship on every single write (fast-domain#354).
        youtube_id = youtube.id
        asset_id = youtube.asset_item_id

        def on_progress(percent: float, stage: str) -> None:
            if not throttle.should_write(percent, stage):
                return
            try:
                self.session.execute(
                    update(AssetItemYoutubeModel)
                    .where(AssetItemYoutubeModel.id == youtube_id)
                    .values(
                        download_progress_percent=percent,
                        download_progress_stage=stage,
                        download_progress_updated_at=datetime.now(timezone.utc),
                    )
                    .execution_options(synchronize_session=False)
                )
                self.session.commit()
            except Exception:
                self.session.rollback()
                logger.warning(
                    "Failed to persist YouTube download progress for asset %d",
                    asset_id,
                )
                return
            throttle.record_write(percent, stage)

        return on_progress

    def _mark_download_failed(
        self,
        youtube: AssetItemYoutubeModel,
        exc: Exception,
        *,
        source: str = "manual",
    ) -> None:
        permanent = (
            isinstance(exc, DownloadError)
            and exc.kind == DownloadFailureKind.PERMANENT
        )
        sanitized_error = sanitize_download_error(str(exc))
        mark_youtube_download_failed(
            youtube,
            sanitized_error,
            count_retry=True,
            permanent=permanent,
        )
        record_asset_job_outcome(
            self.session,
            asset_item_id=youtube.asset_item_id,
            kind="youtube_download",
            status="failed",
            source=source,
            detail={
                "download_mode": youtube.download_mode.value,
                "error": sanitized_error,
                "retry_count": self.RETRYABLE_KIND.read_value(
                    youtube,
                    self.RETRYABLE_KIND.retry_count_column,
                ),
            },
            task_log_id=youtube.download_task_log_id,
            started_at=youtube.download_started_at,
            finished_at=youtube.download_finished_at,
        )

    def _query_download_candidates(
        self,
        *,
        mode: str,
        limit: int | None = None,
        force: bool = False,
        retry_after_days: int | None = None,
        max_retries: int | None = None,
    ) -> list[int]:
        """Return candidate `asset_item_id`s only.

        Loading full models for the whole batch up front would leave them
        sitting in the session's identity map across every later item's
        commits; with `expire_on_commit=True` each of those commits expires
        the rest of the batch too, forcing a re-SELECT (plus the `asset_item`
        `selectin` load) the next time an already-expired item is touched.
        Returning bare ids and loading each row in `_load_download_candidate`
        right before it is processed avoids that (fast-domain#354).
        """
        query = (
            self.session.query(AssetItemYoutubeModel.asset_item_id)
            .join(AssetItemModel, AssetItemModel.id == AssetItemYoutubeModel.asset_item_id)
            .filter(
                AssetItemModel.deleted_at.is_(None),
                AssetItemYoutubeModel.download_requested.is_(True),
            )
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
            query = query.order_by(
                AssetItemYoutubeModel.download_requested_at.asc().nullslast(),
                AssetItemYoutubeModel.asset_item_id.asc(),
            )
            if limit is not None:
                query = query.limit(limit)
            return [row.asset_item_id for row in query.all()]

        query = apply_retryable_mode_filters(
            query,
            mode=mode,
            status_column=self.RETRYABLE_KIND.status_column,
            new_status=YoutubeDownloadStatus.NONE,
            failed_statuses=self.RETRYABLE_KIND.failed_statuses,
            attempted_at_column=self.RETRYABLE_KIND.attempted_at_column,
            retry_count_column=self.RETRYABLE_KIND.retry_count_column,
            disabled_at_column=self.RETRYABLE_KIND.disabled_at_column,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
            force=force,
            all_excluded_statuses={YoutubeDownloadStatus.MANUAL},
            valid_modes={"new", "failed", "all"},
        )

        query = query.order_by(
            AssetItemYoutubeModel.download_requested_at.asc().nullslast(),
            AssetItemYoutubeModel.asset_item_id.asc(),
        )
        if limit is not None:
            query = query.limit(limit)
        return [row.asset_item_id for row in query.all()]

    def _store_outputs(
        self,
        youtube: AssetItemYoutubeModel,
        client_result: DownloadResult,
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
        existing_path = existing_paths.get(prefix)
        if existing_path is not None and Path(existing_path).suffix != path.suffix:
            # A container/selector change (e.g. mp4 -> webm) must not overwrite
            # the old file in place with the wrong suffix; force a new file so
            # `_delete_replaced_files` reaps the stale one after commit.
            existing_path = None
        storage_path, _ = save_or_overwrite_asset_file(
            existing_path=existing_path,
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
        return youtube_download_storage_paths(youtube)

    @staticmethod
    def _normalize_mode(mode: YoutubeDownloadMode | str) -> YoutubeDownloadMode:
        if isinstance(mode, YoutubeDownloadMode):
            return mode
        return YoutubeDownloadMode(str(mode))
