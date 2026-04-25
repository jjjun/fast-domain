"""YouTube thumbnail sync service."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import httpx
from sqlalchemy.orm import Session, joinedload

from fast_domain.assets.models.asset_item import AssetType
from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel, ThumbnailSyncStatus
from fast_domain.assets.repositories.asset_item import SyncAssetItemRepository
from fast_domain.assets.models.asset_item import AssetItemModel
from fast_domain.assets.services._balanced_batch_mixin import BalancedBatchMixin
from fast_domain.assets.services.image_validation import validate_image_bytes
from fast_domain.assets.services.retry_policy import (
    apply_failed_retry_filters,
    build_failed_retry_policy,
    mark_retry_failure,
    mark_retry_success,
)
from fast_domain.assets.services.url_fetch_guard import (
    validate_external_fetch_url,
    validate_external_redirect_url,
)
from fast_domain.config import config as fast_domain_config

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


class YoutubeThumbnailSyncService(BalancedBatchMixin[AssetItemYoutubeModel, ThumbnailSyncResult]):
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

    def sync_thumbnail(
        self,
        youtube_asset_id: int,
        *,
        force: bool = False,
    ) -> ThumbnailSyncResult:
        """Sync thumbnail for a single youtube asset."""
        asset = self.asset_repo.get_by_id(youtube_asset_id)
        if asset is None or asset.type != AssetType.YOUTUBE:
            return ThumbnailSyncResult(youtube_asset_id, "not_found")
        youtube = asset.youtube
        if youtube is None:
            return ThumbnailSyncResult(youtube_asset_id, "not_found")
        return self._sync_thumbnail_model(youtube, force=force)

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
            youtube.thumbnail_sync_status = ThumbnailSyncStatus.FAILED
            mark_retry_failure(
                youtube,
                attempted_at_attr="thumbnail_attempted_at",
                retry_count_attr="thumbnail_retry_count",
            )
            self.session.commit()
            return ThumbnailSyncResult(youtube_asset_id, "failed", "No thumbnail_url")

        try:
            image_bytes = self._download_thumbnail(youtube)
            if image_bytes is None:
                youtube.thumbnail_sync_status = ThumbnailSyncStatus.FAILED
                mark_retry_failure(
                    youtube,
                    attempted_at_attr="thumbnail_attempted_at",
                    retry_count_attr="thumbnail_retry_count",
                )
                self.session.commit()
                return ThumbnailSyncResult(
                    youtube_asset_id, "failed", "Download failed for all URLs"
                )

            storage_path = self._save_thumbnail(youtube, image_bytes)
            youtube.thumbnail_storage_path = storage_path
            youtube.thumbnail_synced_at = datetime.now(timezone.utc)
            youtube.thumbnail_sync_status = ThumbnailSyncStatus.SYNCED
            mark_retry_success(
                youtube,
                attempted_at_attr="thumbnail_attempted_at",
                retry_count_attr="thumbnail_retry_count",
            )
            self.session.commit()
            return ThumbnailSyncResult(youtube_asset_id, "synced")
        except Exception as exc:
            self.session.rollback()
            logger.error("Thumbnail sync failed for asset %d: %s", youtube_asset_id, exc)
            try:
                youtube.thumbnail_sync_status = ThumbnailSyncStatus.FAILED
                mark_retry_failure(
                    youtube,
                    attempted_at_attr="thumbnail_attempted_at",
                    retry_count_attr="thumbnail_retry_count",
                )
                self.session.commit()
            except Exception:
                self.session.rollback()
            return ThumbnailSyncResult(youtube_asset_id, "failed", str(exc))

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
            return [
                self._sync_thumbnail_model(yt, force=force)
                for yt in youtube_models
            ]

        youtube_models = self._query_sync_candidates(
            mode=mode,
            limit=limit,
            force=force,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
        )
        return [
            self._sync_thumbnail_model(yt, force=force)
            for yt in youtube_models
        ]

    def _list_candidates(self, mode: str, limit: int) -> list[AssetItemYoutubeModel]:
        return self._query_sync_candidates(mode=mode, limit=limit)

    def _process_one(self, item: AssetItemYoutubeModel, *, force: bool = False) -> ThumbnailSyncResult:
        return self._sync_thumbnail_model(item, force=force)

    def sync_thumbnails_balanced(self, *, limit: int, force: bool = False) -> list[ThumbnailSyncResult]:
        """Sync thumbnails using a balanced mix of new and stale candidates."""
        return self.process_balanced(limit=limit, force=force)

    def _query_by_asset_ids(
        self,
        asset_ids: list[int],
    ) -> list[AssetItemYoutubeModel]:
        """Bulk-load youtube models by asset IDs to avoid N+1."""
        return (
            self.session.query(AssetItemYoutubeModel)
            .options(joinedload(AssetItemYoutubeModel.asset_item))
            .filter(AssetItemYoutubeModel.asset_item_id.in_(asset_ids))
            .all()
        )

    def _query_sync_candidates(
        self,
        *,
        mode: str,
        limit: int | None = None,
        force: bool = False,
        retry_after_days: int | None = None,
        max_retries: int | None = None,
    ) -> list[AssetItemYoutubeModel]:
        """Query youtube models that need thumbnail sync based on mode."""
        query = (
            self.session.query(AssetItemYoutubeModel)
            .options(joinedload(AssetItemYoutubeModel.asset_item))
        )

        if mode == "new":
            query = query.filter(AssetItemYoutubeModel.thumbnail_sync_status == ThumbnailSyncStatus.NONE)
        elif mode == "failed":
            query = query.filter(AssetItemYoutubeModel.thumbnail_sync_status == ThumbnailSyncStatus.FAILED)
            policy = build_failed_retry_policy(
                retry_after_days=retry_after_days,
                max_retries=max_retries,
                force=force,
            )
            query = apply_failed_retry_filters(
                query,
                attempted_at_column=AssetItemYoutubeModel.thumbnail_attempted_at,
                retry_count_column=AssetItemYoutubeModel.thumbnail_retry_count,
                disabled_at_column=AssetItemYoutubeModel.thumbnail_disabled_at,
                policy=policy,
            )
        elif mode == "stale":
            stale_hours = fast_domain_config.assets.thumbnail_stale_after_hours
            cutoff = datetime.now(timezone.utc) - timedelta(hours=stale_hours)
            query = query.filter(
                AssetItemYoutubeModel.thumbnail_sync_status == ThumbnailSyncStatus.SYNCED,
                AssetItemYoutubeModel.thumbnail_synced_at < cutoff,
            )
        elif mode == "all":
            query = query.filter(
                AssetItemYoutubeModel.thumbnail_sync_status != ThumbnailSyncStatus.MANUAL
            )
        else:
            raise ValueError(f"Invalid mode: {mode}. Must be one of: new, failed, stale, all")

        if limit is not None:
            query = query.limit(limit)

        return query.all()

    def _download_thumbnail(
        self,
        youtube: AssetItemYoutubeModel,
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
            with httpx.Client(timeout=15, follow_redirects=False) as client:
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
                validate_image_bytes(image_bytes)
            except Exception as exc:
                logger.warning("Thumbnail rejected: %s", exc)
                return None

            return image_bytes
        except Exception as exc:
            logger.debug("Thumbnail download failed for %s: %s", url, exc)
            return None

    def _save_thumbnail(
        self,
        youtube: AssetItemYoutubeModel,
        image_bytes: bytes,
    ) -> str:
        """Save thumbnail bytes to disk. Returns the relative storage path."""
        # Re-use existing path if available (overwrite in place)
        if youtube.thumbnail_storage_path:
            full_path = self.upload_root / youtube.thumbnail_storage_path
            full_path.parent.mkdir(parents=True, exist_ok=True)
            full_path.write_bytes(image_bytes)
            return youtube.thumbnail_storage_path

        # Build new path
        from fast_domain.files import file_upload_service

        safe_filename = file_upload_service.generate_safe_filename(
            f"yt_thumb_{youtube.video_id}.jpg",
            "assets_youtube",
        )
        group_dir = fast_domain_config.files.resolve_upload_group_path(
            fast_domain_config.data_path,
            upload_kind="asset",
            group="youtube",
        )
        if group_dir is None:
            raise ValueError("Asset upload path is not configured")

        full_path = Path(group_dir) / safe_filename
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_bytes(image_bytes)

        return file_upload_service.get_relative_path(full_path)
