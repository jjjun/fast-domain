"""Link asset screenshot sync service."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session, joinedload

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel, ScreenshotSyncStatus
from fast_domain.assets.repositories.asset_item import SyncAssetItemRepository
from fast_domain.assets.services._balanced_batch_mixin import BalancedBatchMixin
from fast_domain.assets.services.retry_policy import (
    apply_failed_retry_filters,
    build_failed_retry_policy,
    mark_retry_failure,
    mark_retry_success,
)
from fast_domain.assets.services.url_fetch_guard import validate_external_fetch_url
from fast_domain.config import config as fast_domain_config

logger = logging.getLogger(__name__)


class ScreenshotSyncResult:
    """Result of a single screenshot sync attempt."""

    def __init__(self, asset_id: int, status: str, message: str = ""):
        self.asset_id = asset_id
        self.status = status
        self.message = message


class LinkScreenshotSyncService(BalancedBatchMixin[AssetItemLinkModel, ScreenshotSyncResult]):
    """Capture and store page screenshots for link assets using Playwright."""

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

    def sync_screenshot(
        self,
        link_asset_id: int,
        *,
        force: bool = False,
    ) -> ScreenshotSyncResult:
        """Sync screenshot for a single link asset."""
        asset = self.asset_repo.get_by_id(link_asset_id)
        if asset is None or asset.type != AssetType.LINK:
            return ScreenshotSyncResult(link_asset_id, "not_found")
        link = asset.link
        if link is None:
            return ScreenshotSyncResult(link_asset_id, "not_found")
        return self._sync_screenshot_model(link, force=force)

    def _sync_screenshot_model(
        self,
        link: AssetItemLinkModel,
        *,
        force: bool = False,
    ) -> ScreenshotSyncResult:
        """Sync screenshot using an already-loaded AssetItemLinkModel."""
        link_asset_id = link.asset_item_id

        if link.screenshot_sync_status == ScreenshotSyncStatus.MANUAL and not force:
            return ScreenshotSyncResult(link_asset_id, "skipped_manual")

        if not fast_domain_config.assets.screenshot_enabled:
            return ScreenshotSyncResult(link_asset_id, "skipped_disabled")

        if not link.url:
            link.screenshot_sync_status = ScreenshotSyncStatus.FAILED
            mark_retry_failure(
                link,
                attempted_at_attr="screenshot_attempted_at",
                retry_count_attr="screenshot_retry_count",
            )
            self.session.commit()
            return ScreenshotSyncResult(link_asset_id, "failed", "No URL")

        try:
            image_bytes = self._capture_screenshot(link.url)
            if image_bytes is None:
                link.screenshot_sync_status = ScreenshotSyncStatus.FAILED
                mark_retry_failure(
                    link,
                    attempted_at_attr="screenshot_attempted_at",
                    retry_count_attr="screenshot_retry_count",
                )
                self.session.commit()
                return ScreenshotSyncResult(link_asset_id, "failed", "Screenshot capture failed")

            storage_path = self._save_screenshot(link, image_bytes)
            link.screenshot_storage_path = storage_path
            link.screenshot_synced_at = datetime.now(timezone.utc)
            link.screenshot_sync_status = ScreenshotSyncStatus.SYNCED
            mark_retry_success(
                link,
                attempted_at_attr="screenshot_attempted_at",
                retry_count_attr="screenshot_retry_count",
            )
            self.session.commit()
            return ScreenshotSyncResult(link_asset_id, "synced")
        except Exception as exc:
            self.session.rollback()
            logger.error("Screenshot sync failed for asset %d: %s", link_asset_id, exc)
            try:
                link.screenshot_sync_status = ScreenshotSyncStatus.FAILED
                mark_retry_failure(
                    link,
                    attempted_at_attr="screenshot_attempted_at",
                    retry_count_attr="screenshot_retry_count",
                )
                self.session.commit()
            except Exception:
                self.session.rollback()
            return ScreenshotSyncResult(link_asset_id, "failed", str(exc))

    def sync_screenshots(
        self,
        *,
        mode: str = "new",
        asset_ids: list[int] | None = None,
        limit: int | None = None,
        force: bool = False,
        retry_after_days: int | None = None,
        max_retries: int | None = None,
    ) -> list[ScreenshotSyncResult]:
        """Sync screenshots for multiple link assets."""
        if asset_ids:
            link_models = self._query_by_asset_ids(asset_ids)
            return [self._sync_screenshot_model(lm, force=force) for lm in link_models]

        link_models = self._query_sync_candidates(
            mode=mode,
            limit=limit,
            force=force,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
        )
        return [self._sync_screenshot_model(lm, force=force) for lm in link_models]

    def _list_candidates(self, mode: str, limit: int) -> list[AssetItemLinkModel]:
        return self._query_sync_candidates(mode=mode, limit=limit)

    def _process_one(self, item: AssetItemLinkModel, *, force: bool = False) -> ScreenshotSyncResult:
        return self._sync_screenshot_model(item, force=force)

    def sync_screenshots_balanced(self, *, limit: int, force: bool = False) -> list[ScreenshotSyncResult]:
        """Sync screenshots using a balanced mix of new and stale candidates."""
        return self.process_balanced(limit=limit, force=force)

    def _query_by_asset_ids(self, asset_ids: list[int]) -> list[AssetItemLinkModel]:
        return (
            self.session.query(AssetItemLinkModel)
            .options(joinedload(AssetItemLinkModel.asset_item))
            .filter(AssetItemLinkModel.asset_item_id.in_(asset_ids))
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
    ) -> list[AssetItemLinkModel]:
        query = (
            self.session.query(AssetItemLinkModel)
            .options(joinedload(AssetItemLinkModel.asset_item))
        )

        if mode == "new":
            query = query.filter(
                AssetItemLinkModel.screenshot_sync_status == ScreenshotSyncStatus.NONE
            )
        elif mode == "failed":
            query = query.filter(
                AssetItemLinkModel.screenshot_sync_status == ScreenshotSyncStatus.FAILED
            )
            policy = build_failed_retry_policy(
                retry_after_days=retry_after_days,
                max_retries=max_retries,
                force=force,
            )
            query = apply_failed_retry_filters(
                query,
                attempted_at_column=AssetItemLinkModel.screenshot_attempted_at,
                retry_count_column=AssetItemLinkModel.screenshot_retry_count,
                disabled_at_column=AssetItemLinkModel.screenshot_disabled_at,
                policy=policy,
            )
        elif mode == "stale":
            stale_hours = fast_domain_config.assets.screenshot_stale_after_hours
            cutoff = datetime.now(timezone.utc) - timedelta(hours=stale_hours)
            query = query.filter(
                AssetItemLinkModel.screenshot_sync_status == ScreenshotSyncStatus.SYNCED,
                AssetItemLinkModel.screenshot_synced_at < cutoff,
            )
        elif mode == "all":
            query = query.filter(
                AssetItemLinkModel.screenshot_sync_status != ScreenshotSyncStatus.MANUAL
            )
        else:
            raise ValueError(f"Invalid mode: {mode}. Must be one of: new, failed, stale, all")

        if limit is not None:
            query = query.limit(limit)

        return query.all()

    def _capture_screenshot(self, url: str) -> bytes | None:
        """Capture a page screenshot via Playwright. Returns PNG bytes or None on failure."""
        url = self._validate_screenshot_url(url)

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise RuntimeError(
                "playwright is not installed. "
                "Install it with: pip install playwright && playwright install chromium"
            )

        cfg = fast_domain_config.assets
        timeout_ms = cfg.screenshot_timeout_seconds * 1000
        width = cfg.screenshot_viewport_width
        height = cfg.screenshot_viewport_height

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    args=["--disable-dev-shm-usage"],
                )
                try:
                    context = browser.new_context(
                        viewport={"width": width, "height": height},
                        permissions=[],
                    )
                    page = context.new_page()

                    def guard_route(route, request):
                        if self._should_allow_screenshot_request(
                            request.url,
                            request.resource_type,
                        ):
                            route.continue_()
                        else:
                            route.abort()

                    page.route("**/*", guard_route)
                    page.goto(url, timeout=timeout_ms, wait_until="networkidle")
                    image_bytes = page.screenshot(type="png", full_page=False)
                finally:
                    browser.close()
            return image_bytes
        except Exception as exc:
            logger.warning("Screenshot capture failed for %s: %s", url, exc)
            return None

    def _validate_screenshot_url(self, url: str) -> str:
        return validate_external_fetch_url(
            url,
            allowed_hosts=fast_domain_config.assets.external_fetch_allowed_hosts,
            allow_private_networks=(
                fast_domain_config.assets.external_fetch_allow_private_networks
            ),
        )

    def _should_allow_screenshot_request(self, url: str, resource_type: str) -> bool:
        blocked_types = set(fast_domain_config.assets.screenshot_blocked_resource_types)
        if resource_type in blocked_types:
            return False

        try:
            self._validate_screenshot_url(url)
        except ValueError:
            return False
        return True

    def _save_screenshot(self, link: AssetItemLinkModel, image_bytes: bytes) -> str:
        """Save screenshot bytes to disk. Returns the relative storage path."""
        if link.screenshot_storage_path:
            full_path = self.upload_root / link.screenshot_storage_path
            full_path.parent.mkdir(parents=True, exist_ok=True)
            full_path.write_bytes(image_bytes)
            return link.screenshot_storage_path

        from fast_domain.files import file_upload_service

        safe_filename = file_upload_service.generate_safe_filename(
            f"link_screenshot_{link.asset_item_id}.png",
            "assets_link",
        )
        group_dir = fast_domain_config.files.resolve_upload_group_path(
            fast_domain_config.data_path,
            upload_kind="asset",
            group="link",
        )
        if group_dir is None:
            raise ValueError("Asset upload path is not configured")

        full_path = Path(group_dir) / safe_filename
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_bytes(image_bytes)

        return file_upload_service.get_relative_path(full_path)
