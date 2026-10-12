"""YouTube thumbnail sync service."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session, lazyload

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    ThumbnailSyncStatus,
)
from fast_domain.assets.repositories.asset_item import SyncAssetItemRepository
from fast_domain.assets.services._balanced_batch_mixin import BalancedBatchMixin
from fast_domain.assets.services.asset_job_log_service import record_asset_job_outcome
from fast_domain.assets.services.bounded_parallel import (
    ParallelOutcome,
    normalize_parallelism,
    run_bounded_in_order,
)
from fast_domain.assets.services.candidate_query import (
    apply_retryable_mode_filters,
    find_soft_deleted_asset_ids,
)
from fast_domain.assets.services.image_validation import (
    canonical_image_file_metadata,
    validate_image_bytes,
)
from fast_domain.assets.services.retry_policy import (
    mark_retry_failure,
    mark_retry_success,
)
from fast_domain.assets.services.retryable_kinds import RETRYABLE_KINDS, RetryableKind
from fast_domain.assets.services.storage_helpers import save_or_overwrite_asset_file
from fast_domain.assets.services.sync_item_persistence import (
    commit_and_return,
    rollback_mark_failure_and_return,
)
from fast_domain.assets.services.thumbnail_fetch_client import (
    ThumbnailFetchInput,
    YoutubeThumbnailFetchClient,
)
from fast_domain.config import config as fast_domain_config

logger = logging.getLogger(__name__)


class ThumbnailSyncResult:
    """Result of a single thumbnail sync attempt."""

    def __init__(self, asset_id: int, status: str, message: str = ""):
        self.asset_id = asset_id
        self.status = status
        self.message = message


class YoutubeThumbnailSyncService(BalancedBatchMixin[int, ThumbnailSyncResult]):
    """Download and store YouTube thumbnails as local files."""

    RETRYABLE_KIND = RETRYABLE_KINDS[RetryableKind.YOUTUBE_THUMBNAIL_SYNC]

    def __init__(
        self,
        session: Session,
        *,
        upload_root: Optional[Path] = None,
        fetch_client: YoutubeThumbnailFetchClient | None = None,
    ):
        self.session = session
        self.asset_repo = SyncAssetItemRepository(AssetItemModel, session=session)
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
        self.fetch_client = fetch_client or YoutubeThumbnailFetchClient()

    def _sync_thumbnail_model(
        self,
        youtube: AssetItemYoutubeModel,
        *,
        force: bool = False,
        source: str = "manual",
    ) -> ThumbnailSyncResult:
        """Sync thumbnail using an already-loaded AssetItemYoutubeModel."""
        if not self._needs_thumbnail_download(youtube, force=force):
            return self._finalize_thumbnail(youtube, None, None, force=force, source=source)

        self._mark_thumbnail_started(youtube)
        try:
            image_bytes = self.fetch_client.fetch(
                ThumbnailFetchInput(
                    video_id=youtube.video_id,
                    thumbnail_url=youtube.thumbnail_url,
                )
            )
        except Exception as exc:
            return self._finalize_thumbnail(youtube, None, exc, force=force, source=source)
        return self._finalize_thumbnail(youtube, image_bytes, None, force=force, source=source)

    def sync_thumbnails(
        self,
        *,
        mode: str = "new",
        asset_ids: list[int] | None = None,
        limit: int | None = None,
        force: bool = False,
        retry_after_days: int | None = None,
        max_retries: int | None = None,
        source: str = "manual",
    ) -> list[ThumbnailSyncResult]:
        """Sync thumbnails for multiple youtube assets."""
        if asset_ids:
            youtube_models = self._query_by_asset_ids(asset_ids)
            active_asset_ids = {youtube.asset_item_id for youtube in youtube_models}
            missing_asset_ids = [
                asset_id for asset_id in asset_ids if asset_id not in active_asset_ids
            ]
            deleted_asset_ids = find_soft_deleted_asset_ids(
                self.session,
                missing_asset_ids,
                AssetType.YOUTUBE,
            )
            results = self._sync_thumbnail_models(
                youtube_models,
                force=force,
                source=source,
            )
            results.extend(
                ThumbnailSyncResult(asset_id, "skipped_deleted")
                for asset_id in asset_ids
                if asset_id in deleted_asset_ids
            )
            results.extend(
                ThumbnailSyncResult(asset_id, "not_found")
                for asset_id in missing_asset_ids
                if asset_id not in deleted_asset_ids
            )
            return results

        candidate_ids = self._query_sync_candidates(
            mode=mode,
            limit=limit,
            force=force,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
        )
        if normalize_parallelism(fast_domain_config.assets.thumbnail_sync_parallelism) <= 1:
            return [
                self._process_one(asset_id, force=force, source=source)
                for asset_id in candidate_ids
            ]

        youtube_models = self._query_by_asset_ids(candidate_ids)
        return self._sync_thumbnail_models(youtube_models, force=force, source=source)

    def _list_candidates(self, mode: str, limit: int) -> list[int]:
        return self._query_sync_candidates(mode=mode, limit=limit)

    def _load_sync_candidate(self, asset_id: int) -> AssetItemYoutubeModel | None:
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

    def _process_one(
        self, item: int, *, force: bool = False, source: str = "manual"
    ) -> ThumbnailSyncResult:
        youtube = self._load_sync_candidate(item)
        if youtube is None:
            return ThumbnailSyncResult(item, "not_found")
        return self._sync_thumbnail_model(youtube, force=force, source=source)

    def sync_thumbnails_balanced(
        self, *, limit: int, force: bool = False, source: str = "manual"
    ) -> list[ThumbnailSyncResult]:
        """Sync thumbnails using a balanced mix of new and stale candidates."""
        if normalize_parallelism(fast_domain_config.assets.thumbnail_sync_parallelism) <= 1:
            return self.process_balanced(limit=limit, force=force, source=source)
        from fast_domain.utils.fetch import fetch_balanced

        candidate_ids = fetch_balanced(
            new_fn=lambda n: self._list_candidates("new", n),
            stale_fn=lambda n: self._list_candidates("stale", n),
            limit=limit,
        )
        youtube_models = self._query_by_asset_ids(candidate_ids)
        return self._sync_thumbnail_models(youtube_models, force=force, source=source)

    def _query_by_asset_ids(
        self,
        asset_ids: list[int],
    ) -> list[AssetItemYoutubeModel]:
        """Bulk-load youtube models by asset IDs to avoid N+1."""
        return (
            self.session.query(AssetItemYoutubeModel)
            .join(AssetItemModel, AssetItemModel.id == AssetItemYoutubeModel.asset_item_id)
            .filter(AssetItemModel.deleted_at.is_(None))
            .filter(AssetItemYoutubeModel.asset_item_id.in_(asset_ids))
            .all()
        )

    def _mark_thumbnail_failed(
        self,
        youtube: AssetItemYoutubeModel,
        *,
        message: str,
        source: str = "manual",
    ) -> None:
        youtube.thumbnail_sync_status = ThumbnailSyncStatus.FAILED
        mark_retry_failure(
            youtube,
            attempted_at_column=self.RETRYABLE_KIND.attempted_at_column,
            retry_count_column=self.RETRYABLE_KIND.retry_count_column,
        )
        record_asset_job_outcome(
            self.session,
            asset_item_id=youtube.asset_item_id,
            kind="youtube_thumbnail_sync",
            status="failed",
            source=source,
            detail={
                "error": message,
                "retry_count": self.RETRYABLE_KIND.read_value(
                    youtube,
                    self.RETRYABLE_KIND.retry_count_column,
                ),
            },
            started_at=self.RETRYABLE_KIND.read_value(
                youtube,
                self.RETRYABLE_KIND.attempted_at_column,
            ),
            finished_at=self.RETRYABLE_KIND.read_value(
                youtube,
                self.RETRYABLE_KIND.attempted_at_column,
            ),
        )

    def _sync_thumbnail_models(
        self,
        youtube_models: list[AssetItemYoutubeModel],
        *,
        force: bool = False,
        source: str = "manual",
    ) -> list[ThumbnailSyncResult]:
        parallelism = normalize_parallelism(fast_domain_config.assets.thumbnail_sync_parallelism)
        if parallelism <= 1:
            return [
                self._sync_thumbnail_model(youtube, force=force, source=source)
                for youtube in youtube_models
            ]

        download_targets = [
            youtube
            for youtube in youtube_models
            if self._needs_thumbnail_download(youtube, force=force)
        ]
        for youtube in download_targets:
            self._mark_thumbnail_started(youtube)

        # Persist each chunk's downloaded bytes before fetching the next
        # chunk, so peak memory stays bounded by chunk size rather than the
        # whole batch (fast-domain#356).
        chunk_size = max(parallelism * 4, 1)
        results_by_asset_id: dict[int, ThumbnailSyncResult] = {}
        for chunk_start in range(0, len(download_targets), chunk_size):
            chunk = download_targets[chunk_start : chunk_start + chunk_size]
            chunk_inputs = [
                ThumbnailFetchInput(
                    video_id=youtube.video_id,
                    thumbnail_url=youtube.thumbnail_url,
                )
                for youtube in chunk
            ]
            chunk_outcomes = run_bounded_in_order(
                chunk_inputs,
                self.fetch_client.fetch,
                max_workers=parallelism,
            )
            for youtube, outcome in zip(chunk, chunk_outcomes):
                results_by_asset_id[youtube.asset_item_id] = (
                    self._sync_thumbnail_model_with_download_outcome(
                        youtube, outcome, force=force, source=source
                    )
                )

        results: list[ThumbnailSyncResult] = []
        for youtube in youtube_models:
            result = results_by_asset_id.get(youtube.asset_item_id)
            if result is None:
                result = self._sync_thumbnail_model(youtube, force=force, source=source)
            results.append(result)
        return results

    @staticmethod
    def _needs_thumbnail_download(
        youtube: AssetItemYoutubeModel,
        *,
        force: bool = False,
    ) -> bool:
        if youtube.thumbnail_sync_status == ThumbnailSyncStatus.MANUAL and not force:
            return False
        return bool(youtube.thumbnail_url)

    def _sync_thumbnail_model_with_download_outcome(
        self,
        youtube: AssetItemYoutubeModel,
        outcome: ParallelOutcome[bytes | None],
        *,
        force: bool = False,
        source: str = "manual",
    ) -> ThumbnailSyncResult:
        return self._finalize_thumbnail(
            youtube, outcome.value, outcome.error, force=force, source=source
        )

    def _finalize_thumbnail(
        self,
        youtube: AssetItemYoutubeModel,
        image_bytes: bytes | None,
        error: Exception | None,
        *,
        force: bool = False,
        source: str = "manual",
    ) -> ThumbnailSyncResult:
        """Persist a thumbnail download outcome, shared by the inline and parallel paths."""
        youtube_asset_id = youtube.asset_item_id

        if youtube.thumbnail_sync_status == ThumbnailSyncStatus.MANUAL and not force:
            return ThumbnailSyncResult(youtube_asset_id, "skipped_manual")

        if not youtube.thumbnail_url:
            self._mark_thumbnail_failed(youtube, message="No thumbnail_url", source=source)
            return commit_and_return(
                self.session,
                ThumbnailSyncResult(youtube_asset_id, "failed", "No thumbnail_url"),
            )

        if error is not None:
            return rollback_mark_failure_and_return(
                self.session,
                error,
                logger=logger,
                log_message="Thumbnail sync failed for asset %d: %s",
                log_args=(youtube_asset_id, error),
                mark_failure=lambda err: self._mark_thumbnail_failed(
                    youtube, message=str(err), source=source
                ),
                result_factory=lambda err: ThumbnailSyncResult(
                    youtube_asset_id,
                    "failed",
                    str(err),
                ),
            )

        if image_bytes is None:
            self._mark_thumbnail_failed(
                youtube, message="Download failed for all URLs", source=source
            )
            return commit_and_return(
                self.session,
                ThumbnailSyncResult(
                    youtube_asset_id,
                    "failed",
                    "Download failed for all URLs",
                ),
            )

        try:
            old_thumbnail_path = youtube.thumbnail_storage_path
            storage_path = self._save_thumbnail(youtube, image_bytes)
            youtube.thumbnail_storage_path = storage_path
            youtube.thumbnail_synced_at = datetime.now(timezone.utc)
            youtube.thumbnail_sync_status = ThumbnailSyncStatus.SYNCED
            mark_retry_success(
                youtube,
                attempted_at_column=self.RETRYABLE_KIND.attempted_at_column,
                retry_count_column=self.RETRYABLE_KIND.retry_count_column,
            )
            record_asset_job_outcome(
                self.session,
                asset_item_id=youtube_asset_id,
                kind="youtube_thumbnail_sync",
                status="succeeded",
                source=source,
                task_log_id=None,
                started_at=self.RETRYABLE_KIND.read_value(
                    youtube,
                    self.RETRYABLE_KIND.attempted_at_column,
                ),
                finished_at=youtube.thumbnail_synced_at,
            )
            return commit_and_return(
                self.session,
                ThumbnailSyncResult(youtube_asset_id, "synced"),
                after_commit=lambda: self._delete_replaced_thumbnail(
                    old_thumbnail_path, storage_path
                ),
            )
        except Exception as exc:
            return rollback_mark_failure_and_return(
                self.session,
                exc,
                logger=logger,
                log_message="Thumbnail sync failed for asset %d: %s",
                log_args=(youtube_asset_id, exc),
                mark_failure=lambda err: self._mark_thumbnail_failed(
                    youtube, message=str(err), source=source
                ),
                result_factory=lambda error: ThumbnailSyncResult(
                    youtube_asset_id,
                    "failed",
                    str(error),
                ),
            )

    def _query_sync_candidates(
        self,
        *,
        mode: str,
        limit: int | None = None,
        force: bool = False,
        retry_after_days: int | None = None,
        max_retries: int | None = None,
    ) -> list[int]:
        """Query candidate `asset_item_id`s that need thumbnail sync based on mode.

        Loading full models for the whole batch up front would leave them
        sitting in the session's identity map across every later item's
        commits; with `expire_on_commit=True` each of those commits expires
        the rest of the batch too, forcing a re-SELECT (plus the `asset_item`
        `selectin` load) the next time an already-expired item is touched.
        Returning bare ids and loading each row in `_load_sync_candidate`
        right before it is processed avoids that (fast-domain#354).
        """
        query = (
            self.session.query(AssetItemYoutubeModel.asset_item_id)
            .join(AssetItemModel, AssetItemModel.id == AssetItemYoutubeModel.asset_item_id)
            .filter(AssetItemModel.deleted_at.is_(None))
        )
        query = apply_retryable_mode_filters(
            query,
            mode=mode,
            status_column=self.RETRYABLE_KIND.status_column,
            new_status=ThumbnailSyncStatus.NONE,
            failed_statuses=self.RETRYABLE_KIND.failed_statuses,
            attempted_at_column=self.RETRYABLE_KIND.attempted_at_column,
            retry_count_column=self.RETRYABLE_KIND.retry_count_column,
            disabled_at_column=self.RETRYABLE_KIND.disabled_at_column,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
            force=force,
            stale_status=ThumbnailSyncStatus.SYNCED,
            stale_at_column=AssetItemYoutubeModel.thumbnail_synced_at,
            stale_after_hours=fast_domain_config.assets.thumbnail_stale_after_hours,
            all_excluded_statuses={ThumbnailSyncStatus.MANUAL},
        )

        query = query.order_by(
            self.RETRYABLE_KIND.attempted_at_column.asc().nulls_first(),
            AssetItemYoutubeModel.asset_item_id.asc(),
        )

        if limit is not None:
            query = query.limit(limit)

        return [row.asset_item_id for row in query.all()]

    def _mark_thumbnail_started(self, youtube: AssetItemYoutubeModel) -> None:
        self.RETRYABLE_KIND.write_value(
            youtube,
            self.RETRYABLE_KIND.attempted_at_column,
            datetime.now(timezone.utc),
        )
        self.session.commit()

    def _save_thumbnail(
        self,
        youtube: AssetItemYoutubeModel,
        image_bytes: bytes,
    ) -> str:
        """Save thumbnail bytes to disk. Returns the relative storage path."""
        image_format, _ = validate_image_bytes(
            image_bytes,
            allowed_formats=fast_domain_config.assets.thumbnail_allowed_formats,
        )
        ext, _ = canonical_image_file_metadata(image_format)
        existing_path = youtube.thumbnail_storage_path
        if existing_path and Path(existing_path).suffix != ext:
            # A format change (e.g. JPEG -> WebP) must not overwrite the old
            # file in place with the wrong suffix; force a new file so the
            # caller can reap the stale one after commit.
            existing_path = None
        storage_path, _ = save_or_overwrite_asset_file(
            existing_path=existing_path,
            upload_root=self.upload_root,
            group="youtube",
            filename=f"yt_thumb_{youtube.video_id}{ext}",
            content=image_bytes,
        )
        return storage_path

    @staticmethod
    def _delete_replaced_thumbnail(old_path: str | None, new_path: str) -> None:
        if not old_path or old_path == new_path:
            return
        from fast_domain.files import file_upload_service

        try:
            file_upload_service.delete_file(old_path)
        except Exception:
            logger.warning("Failed to delete replaced thumbnail file: %s", old_path)
