"""YouTube thumbnail sync service."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

from sqlalchemy.orm import Session, lazyload

from fast_domain.assets.models.asset_item import AssetItemModel
from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    ThumbnailSyncStatus,
)
from fast_domain.assets.repositories.asset_item import SyncAssetItemRepository
from fast_domain.assets.services._balanced_batch_mixin import BalancedBatchMixin
from fast_domain.assets.services.bounded_parallel import (
    ParallelOutcome,
    normalize_parallelism,
    run_bounded_in_order,
)
from fast_domain.assets.services.candidate_query import apply_retryable_mode_filters
from fast_domain.assets.services.image_validation import (
    canonical_image_file_metadata,
    validate_image_bytes,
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
from fast_domain.egress.config import EGRESS_PROFILE_ASSETS
from fast_domain.egress.httpx_client import build_guarded_httpx_client
from fast_domain.egress.proxy import ProxyRequiredError
from fast_domain.egress.url_guard import (
    validate_external_fetch_url,
    validate_external_redirect_url,
)

logger = logging.getLogger(__name__)

# Fallback thumbnail resolution order
YOUTUBE_THUMBNAIL_FALLBACKS = [
    "maxresdefault",
    "hqdefault",
    "mqdefault",
]


class ThumbnailSyncResult:
    """Result of a single thumbnail sync attempt."""

    def __init__(self, asset_id: int, status: str, message: str = ""):
        self.asset_id = asset_id
        self.status = status
        self.message = message


@dataclass(frozen=True)
class _ThumbnailDownloadInput:
    video_id: str
    thumbnail_url: str


class YoutubeThumbnailSyncService(BalancedBatchMixin[int, ThumbnailSyncResult]):
    """Download and store YouTube thumbnails as local files."""

    def __init__(
        self,
        session: Session,
        *,
        upload_root: Optional[Path] = None,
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

    def _sync_thumbnail_model(
        self,
        youtube: AssetItemYoutubeModel,
        *,
        force: bool = False,
    ) -> ThumbnailSyncResult:
        """Sync thumbnail using an already-loaded AssetItemYoutubeModel."""
        youtube_asset_id = youtube.asset_item_id

        if youtube.thumbnail_sync_status == ThumbnailSyncStatus.MANUAL and not force:
            return ThumbnailSyncResult(youtube_asset_id, "skipped_manual")

        if not youtube.thumbnail_url:
            self._mark_thumbnail_failed(youtube)
            return commit_and_return(
                self.session,
                ThumbnailSyncResult(youtube_asset_id, "failed", "No thumbnail_url"),
            )

        try:
            image_bytes = self._download_thumbnail(youtube)
            if image_bytes is None:
                self._mark_thumbnail_failed(youtube)
                return commit_and_return(
                    self.session,
                    ThumbnailSyncResult(
                        youtube_asset_id,
                        "failed",
                        "Download failed for all URLs",
                    ),
                )

            old_thumbnail_path = youtube.thumbnail_storage_path
            storage_path = self._save_thumbnail(youtube, image_bytes)
            youtube.thumbnail_storage_path = storage_path
            youtube.thumbnail_synced_at = datetime.now(timezone.utc)
            youtube.thumbnail_sync_status = ThumbnailSyncStatus.SYNCED
            mark_retry_success(
                youtube,
                attempted_at_attr="thumbnail_attempted_at",
                retry_count_attr="thumbnail_retry_count",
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
                mark_failure=lambda _: self._mark_thumbnail_failed(youtube),
                result_factory=lambda error: ThumbnailSyncResult(
                    youtube_asset_id,
                    "failed",
                    str(error),
                ),
            )

    def sync_thumbnails(
        self,
        *,
        mode: str = "new",
        asset_ids: list[int] | None = None,
        limit: int | None = None,
        force: bool = False,
        retry_after_days: int | None = None,
        max_retries: int | None = None,
    ) -> list[ThumbnailSyncResult]:
        """Sync thumbnails for multiple youtube assets."""
        if asset_ids:
            youtube_models = self._query_by_asset_ids(asset_ids)
            return self._sync_thumbnail_models(youtube_models, force=force)

        candidate_ids = self._query_sync_candidates(
            mode=mode,
            limit=limit,
            force=force,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
        )
        if normalize_parallelism(fast_domain_config.assets.thumbnail_sync_parallelism) <= 1:
            return [self._process_one(asset_id, force=force) for asset_id in candidate_ids]

        youtube_models = self._query_by_asset_ids(candidate_ids)
        return self._sync_thumbnail_models(youtube_models, force=force)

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
            .one_or_none()
        )

    def _process_one(self, item: int, *, force: bool = False) -> ThumbnailSyncResult:
        youtube = self._load_sync_candidate(item)
        if youtube is None:
            return ThumbnailSyncResult(item, "not_found")
        return self._sync_thumbnail_model(youtube, force=force)

    def sync_thumbnails_balanced(self, *, limit: int, force: bool = False) -> list[ThumbnailSyncResult]:
        """Sync thumbnails using a balanced mix of new and stale candidates."""
        if normalize_parallelism(fast_domain_config.assets.thumbnail_sync_parallelism) <= 1:
            return self.process_balanced(limit=limit, force=force)
        from fast_domain.utils.fetch import fetch_balanced

        candidate_ids = fetch_balanced(
            new_fn=lambda n: self._list_candidates("new", n),
            stale_fn=lambda n: self._list_candidates("stale", n),
            limit=limit,
        )
        youtube_models = self._query_by_asset_ids(candidate_ids)
        return self._sync_thumbnail_models(youtube_models, force=force)

    def _query_by_asset_ids(
        self,
        asset_ids: list[int],
    ) -> list[AssetItemYoutubeModel]:
        """Bulk-load youtube models by asset IDs to avoid N+1."""
        return (
            self.session.query(AssetItemYoutubeModel)
            .filter(AssetItemYoutubeModel.asset_item_id.in_(asset_ids))
            .all()
        )

    @staticmethod
    def _mark_thumbnail_failed(youtube: AssetItemYoutubeModel) -> None:
        youtube.thumbnail_sync_status = ThumbnailSyncStatus.FAILED
        mark_retry_failure(
            youtube,
            attempted_at_attr="thumbnail_attempted_at",
            retry_count_attr="thumbnail_retry_count",
        )

    def _sync_thumbnail_models(
        self,
        youtube_models: list[AssetItemYoutubeModel],
        *,
        force: bool = False,
    ) -> list[ThumbnailSyncResult]:
        parallelism = normalize_parallelism(fast_domain_config.assets.thumbnail_sync_parallelism)
        if parallelism <= 1:
            return [
                self._sync_thumbnail_model(youtube, force=force)
                for youtube in youtube_models
            ]

        download_targets = [
            youtube
            for youtube in youtube_models
            if self._needs_thumbnail_download(youtube, force=force)
        ]
        download_inputs = [
            _ThumbnailDownloadInput(
                video_id=youtube.video_id,
                thumbnail_url=youtube.thumbnail_url,
            )
            for youtube in download_targets
        ]
        outcomes = run_bounded_in_order(
            download_inputs,
            self._download_thumbnail,
            max_workers=parallelism,
        )
        outcomes_by_asset_id = {
            youtube.asset_item_id: outcome
            for youtube, outcome in zip(download_targets, outcomes)
        }

        results: list[ThumbnailSyncResult] = []
        for youtube in youtube_models:
            outcome = outcomes_by_asset_id.get(youtube.asset_item_id)
            if outcome is None:
                results.append(self._sync_thumbnail_model(youtube, force=force))
                continue
            results.append(
                self._sync_thumbnail_model_with_download_outcome(
                    youtube,
                    outcome,
                    force=force,
                )
            )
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
    ) -> ThumbnailSyncResult:
        youtube_asset_id = youtube.asset_item_id

        if youtube.thumbnail_sync_status == ThumbnailSyncStatus.MANUAL and not force:
            return ThumbnailSyncResult(youtube_asset_id, "skipped_manual")

        if not youtube.thumbnail_url:
            self._mark_thumbnail_failed(youtube)
            return commit_and_return(
                self.session,
                ThumbnailSyncResult(youtube_asset_id, "failed", "No thumbnail_url"),
            )

        if outcome.error is not None:
            return rollback_mark_failure_and_return(
                self.session,
                outcome.error,
                logger=logger,
                log_message="Thumbnail sync failed for asset %d: %s",
                log_args=(youtube_asset_id, outcome.error),
                mark_failure=lambda _: self._mark_thumbnail_failed(youtube),
                result_factory=lambda error: ThumbnailSyncResult(
                    youtube_asset_id,
                    "failed",
                    str(error),
                ),
            )

        image_bytes = outcome.value
        if image_bytes is None:
            self._mark_thumbnail_failed(youtube)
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
                attempted_at_attr="thumbnail_attempted_at",
                retry_count_attr="thumbnail_retry_count",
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
                mark_failure=lambda _: self._mark_thumbnail_failed(youtube),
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
        query = self.session.query(AssetItemYoutubeModel.asset_item_id)
        query = apply_retryable_mode_filters(
            query,
            mode=mode,
            status_column=AssetItemYoutubeModel.thumbnail_sync_status,
            new_status=ThumbnailSyncStatus.NONE,
            failed_statuses=ThumbnailSyncStatus.FAILED,
            attempted_at_column=AssetItemYoutubeModel.thumbnail_attempted_at,
            retry_count_column=AssetItemYoutubeModel.thumbnail_retry_count,
            disabled_at_column=AssetItemYoutubeModel.thumbnail_disabled_at,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
            force=force,
            stale_status=ThumbnailSyncStatus.SYNCED,
            stale_at_column=AssetItemYoutubeModel.thumbnail_synced_at,
            stale_after_hours=fast_domain_config.assets.thumbnail_stale_after_hours,
            all_excluded_statuses={ThumbnailSyncStatus.MANUAL},
        )

        query = query.order_by(AssetItemYoutubeModel.asset_item_id.asc())

        if limit is not None:
            query = query.limit(limit)

        return [row.asset_item_id for row in query.all()]

    def _download_thumbnail(
        self,
        youtube: Any,
    ) -> bytes | None:
        """Download thumbnail image bytes. Returns None if all attempts fail."""
        allowed_hosts = fast_domain_config.assets.thumbnail_allowed_hosts
        max_size = fast_domain_config.assets.thumbnail_max_size_bytes

        # Try the stored thumbnail_url first
        urls_to_try = [youtube.thumbnail_url]

        # If it's a standard YouTube thumbnail URL, also try fallback resolutions
        for resolution in YOUTUBE_THUMBNAIL_FALLBACKS:
            fallback_url = (
                f"https://img.youtube.com/vi/{youtube.video_id}/{resolution}.jpg"
            )
            if fallback_url not in urls_to_try:
                urls_to_try.append(fallback_url)

        for url in urls_to_try:
            result = self._try_download(url, allowed_hosts=allowed_hosts, max_size=max_size)
            if result is not None:
                return result

        return None

    def _try_download(
        self,
        url: str,
        *,
        allowed_hosts: list[str],
        max_size: int,
    ) -> bytes | None:
        """Try to download an image from a URL with security checks."""
        try:
            current_url = validate_external_fetch_url(
                url,
                allowed_hosts=allowed_hosts,
                allow_private_networks=fast_domain_config.assets.external_fetch_allow_private_networks,
            )
        except ValueError as exc:
            parsed = urlparse(url)
            logger.warning("Thumbnail download blocked for host %s: %s", parsed.hostname, exc)
            return None

        try:
            with build_guarded_httpx_client(
                profile=EGRESS_PROFILE_ASSETS,
                timeout=15,
                follow_redirects=False,
                allow_private_networks=fast_domain_config.assets.external_fetch_allow_private_networks,
            ) as client:
                for _ in range(fast_domain_config.assets.external_fetch_max_redirects + 1):
                    with client.stream("GET", current_url) as response:
                        if 300 <= response.status_code < 400:
                            current_url = validate_external_redirect_url(
                                base_url=current_url,
                                location=response.headers.get("location") or "",
                                allowed_hosts=allowed_hosts,
                                allow_private_networks=(
                                    fast_domain_config.assets.external_fetch_allow_private_networks
                                ),
                            )
                            continue

                        if response.status_code != 200:
                            return None

                        content_type = response.headers.get("content-type", "")
                        if not content_type.startswith("image/"):
                            logger.warning("Thumbnail rejected: content-type %s", content_type)
                            return None

                        chunks = []
                        total = 0
                        for chunk in response.iter_bytes(chunk_size=8192):
                            total += len(chunk)
                            if total > max_size:
                                logger.warning(
                                    "Thumbnail rejected: size exceeds %d bytes", max_size
                                )
                                return None
                            chunks.append(chunk)
                        break
                else:
                    logger.warning("Thumbnail rejected: too many redirects")
                    return None

            image_bytes = b"".join(chunks)

            try:
                validate_image_bytes(
                    image_bytes,
                    allowed_formats=fast_domain_config.assets.thumbnail_allowed_formats,
                )
            except Exception as exc:
                logger.warning("Thumbnail rejected: %s", exc)
                return None

            return image_bytes
        except ProxyRequiredError:
            # An operator misconfiguration. Swallowing it here would retry the
            # fallback resolutions and burn the asset's retry budget as if
            # YouTube had 404'd.
            raise
        except Exception as exc:
            logger.debug("Thumbnail download failed for %s: %s", url, exc)
            return None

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
