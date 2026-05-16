"""Link asset screenshot sync service."""

from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping, Optional

import httpx

from sqlalchemy.orm import Session

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel, ScreenshotSyncStatus
from fast_domain.assets.repositories.asset_item import SyncAssetItemRepository
from fast_domain.assets.services._balanced_batch_mixin import BalancedBatchMixin
from fast_domain.assets.services.bounded_parallel import (
    ParallelOutcome,
    normalize_parallelism,
)
from fast_domain.assets.services.candidate_query import apply_retryable_mode_filters
from fast_domain.assets.services.guarded_httpx import (
    build_guarded_async_httpx_client,
    build_guarded_httpx_client,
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
from fast_domain.assets.services.url_fetch_guard import validate_external_fetch_url
from fast_domain.config import config as fast_domain_config

logger = logging.getLogger(__name__)

_SCREENSHOT_REQUEST_HEADER_ALLOWLIST = {
    "accept",
    "accept-language",
    "referer",
    "user-agent",
}
_SCREENSHOT_RESPONSE_HEADER_BLOCKLIST = {
    "connection",
    "content-encoding",
    "content-length",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}
_SCREENSHOT_ROUTE_METHODS = {"GET", "HEAD"}


class ScreenshotSyncResult:
    """Result of a single screenshot sync attempt."""

    def __init__(self, asset_id: int, status: str, message: str = ""):
        self.asset_id = asset_id
        self.status = status
        self.message = message


@dataclass(frozen=True)
class _ScreenshotCaptureInput:
    asset_id: int
    url: str


class _OutboundFetchBudget:
    def __init__(self, limit: int | None):
        self.limit = limit
        self.used = 0

    def has_remaining(self) -> bool:
        return self.limit is None or self.used < self.limit

    def try_acquire(self) -> bool:
        if not self.has_remaining():
            return False
        self.used += 1
        return True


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
        asset = self.asset_repo.get_by_id(
            link_asset_id,
            options=SyncAssetItemRepository.type_detail_load_options(AssetType.LINK),
        )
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
        browser=None,
    ) -> ScreenshotSyncResult:
        """Sync screenshot using an already-loaded AssetItemLinkModel."""
        link_asset_id = link.asset_item_id

        if link.screenshot_sync_status == ScreenshotSyncStatus.MANUAL and not force:
            return ScreenshotSyncResult(link_asset_id, "skipped_manual")

        if not fast_domain_config.assets.screenshot_enabled:
            return ScreenshotSyncResult(link_asset_id, "skipped_disabled")

        if not link.url:
            self._mark_screenshot_failed(link)
            return commit_and_return(
                self.session,
                ScreenshotSyncResult(link_asset_id, "failed", "No URL"),
            )

        try:
            image_bytes = self._capture_screenshot(link.url, browser=browser)
            if image_bytes is None:
                self._mark_screenshot_failed(link)
                return commit_and_return(
                    self.session,
                    ScreenshotSyncResult(link_asset_id, "failed", "Screenshot capture failed"),
                )

            storage_path = self._save_screenshot(link, image_bytes)
            link.screenshot_storage_path = storage_path
            link.screenshot_synced_at = datetime.now(timezone.utc)
            link.screenshot_sync_status = ScreenshotSyncStatus.SYNCED
            mark_retry_success(
                link,
                attempted_at_attr="screenshot_attempted_at",
                retry_count_attr="screenshot_retry_count",
            )
            return commit_and_return(
                self.session,
                ScreenshotSyncResult(link_asset_id, "synced"),
            )
        except Exception as exc:
            return rollback_mark_failure_and_return(
                self.session,
                exc,
                logger=logger,
                log_message="Screenshot sync failed for asset %d: %s",
                log_args=(link_asset_id, exc),
                mark_failure=lambda _: self._mark_screenshot_failed(link),
                result_factory=lambda error: ScreenshotSyncResult(
                    link_asset_id,
                    "failed",
                    str(error),
                ),
            )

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
            return self._sync_screenshot_models(link_models, force=force)

        link_models = self._query_sync_candidates(
            mode=mode,
            limit=limit,
            force=force,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
        )
        return self._sync_screenshot_models(link_models, force=force)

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
        query = self.session.query(AssetItemLinkModel)
        query = apply_retryable_mode_filters(
            query,
            mode=mode,
            status_column=AssetItemLinkModel.screenshot_sync_status,
            new_status=ScreenshotSyncStatus.NONE,
            failed_statuses=ScreenshotSyncStatus.FAILED,
            attempted_at_column=AssetItemLinkModel.screenshot_attempted_at,
            retry_count_column=AssetItemLinkModel.screenshot_retry_count,
            disabled_at_column=AssetItemLinkModel.screenshot_disabled_at,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
            force=force,
            stale_status=ScreenshotSyncStatus.SYNCED,
            stale_at_column=AssetItemLinkModel.screenshot_synced_at,
            stale_after_hours=fast_domain_config.assets.screenshot_stale_after_hours,
            all_excluded_statuses={ScreenshotSyncStatus.MANUAL},
        )

        if limit is not None:
            query = query.limit(limit)

        return query.all()

    def _sync_screenshot_models(
        self,
        link_models: list[AssetItemLinkModel],
        *,
        force: bool = False,
    ) -> list[ScreenshotSyncResult]:
        if not any(self._needs_screenshot_capture(link, force=force) for link in link_models):
            return [self._sync_screenshot_model(link, force=force) for link in link_models]

        parallelism = normalize_parallelism(fast_domain_config.assets.screenshot_parallelism)
        if parallelism > 1:
            return self._sync_screenshot_models_with_parallel_capture(
                link_models,
                force=force,
                parallelism=parallelism,
            )

        with ExitStack() as stack:
            browser = None
            try:
                browser = stack.enter_context(self._open_screenshot_browser())
            except Exception as exc:
                logger.warning("Shared screenshot browser launch failed: %s", exc)

            return [
                self._sync_screenshot_model(link, force=force, browser=browser)
                for link in link_models
            ]

    def _sync_screenshot_models_with_parallel_capture(
        self,
        link_models: list[AssetItemLinkModel],
        *,
        force: bool,
        parallelism: int,
    ) -> list[ScreenshotSyncResult]:
        capture_targets = [
            link
            for link in link_models
            if self._needs_screenshot_capture(link, force=force)
        ]
        capture_inputs = [
            _ScreenshotCaptureInput(asset_id=link.asset_item_id, url=link.url)
            for link in capture_targets
        ]
        outcomes = self._capture_screenshot_inputs_parallel(
            capture_inputs,
            parallelism=parallelism,
        )
        outcomes_by_asset_id = {
            link.asset_item_id: outcome
            for link, outcome in zip(capture_targets, outcomes)
        }

        results: list[ScreenshotSyncResult] = []
        for link in link_models:
            outcome = outcomes_by_asset_id.get(link.asset_item_id)
            if outcome is None:
                results.append(self._sync_screenshot_model(link, force=force))
                continue
            results.append(
                self._sync_screenshot_model_with_capture_outcome(
                    link,
                    outcome,
                    force=force,
                )
            )
        return results

    def _needs_screenshot_capture(
        self,
        link: AssetItemLinkModel,
        *,
        force: bool = False,
    ) -> bool:
        if link.screenshot_sync_status == ScreenshotSyncStatus.MANUAL and not force:
            return False
        if not fast_domain_config.assets.screenshot_enabled:
            return False
        return bool(link.url)

    @staticmethod
    def _mark_screenshot_failed(link: AssetItemLinkModel) -> None:
        link.screenshot_sync_status = ScreenshotSyncStatus.FAILED
        mark_retry_failure(
            link,
            attempted_at_attr="screenshot_attempted_at",
            retry_count_attr="screenshot_retry_count",
        )

    def _sync_screenshot_model_with_capture_outcome(
        self,
        link: AssetItemLinkModel,
        outcome: ParallelOutcome[bytes | None],
        *,
        force: bool = False,
    ) -> ScreenshotSyncResult:
        link_asset_id = link.asset_item_id

        if link.screenshot_sync_status == ScreenshotSyncStatus.MANUAL and not force:
            return ScreenshotSyncResult(link_asset_id, "skipped_manual")

        if not fast_domain_config.assets.screenshot_enabled:
            return ScreenshotSyncResult(link_asset_id, "skipped_disabled")

        if not link.url:
            self._mark_screenshot_failed(link)
            return commit_and_return(
                self.session,
                ScreenshotSyncResult(link_asset_id, "failed", "No URL"),
            )

        if outcome.error is not None:
            return rollback_mark_failure_and_return(
                self.session,
                outcome.error,
                logger=logger,
                log_message="Screenshot sync failed for asset %d: %s",
                log_args=(link_asset_id, outcome.error),
                mark_failure=lambda _: self._mark_screenshot_failed(link),
                result_factory=lambda error: ScreenshotSyncResult(
                    link_asset_id,
                    "failed",
                    str(error),
                ),
            )

        image_bytes = outcome.value
        if image_bytes is None:
            self._mark_screenshot_failed(link)
            return commit_and_return(
                self.session,
                ScreenshotSyncResult(link_asset_id, "failed", "Screenshot capture failed"),
            )

        try:
            storage_path = self._save_screenshot(link, image_bytes)
            link.screenshot_storage_path = storage_path
            link.screenshot_synced_at = datetime.now(timezone.utc)
            link.screenshot_sync_status = ScreenshotSyncStatus.SYNCED
            mark_retry_success(
                link,
                attempted_at_attr="screenshot_attempted_at",
                retry_count_attr="screenshot_retry_count",
            )
            return commit_and_return(
                self.session,
                ScreenshotSyncResult(link_asset_id, "synced"),
            )
        except Exception as exc:
            return rollback_mark_failure_and_return(
                self.session,
                exc,
                logger=logger,
                log_message="Screenshot sync failed for asset %d: %s",
                log_args=(link_asset_id, exc),
                mark_failure=lambda _: self._mark_screenshot_failed(link),
                result_factory=lambda error: ScreenshotSyncResult(
                    link_asset_id,
                    "failed",
                    str(error),
                ),
            )

    def _capture_screenshot_inputs_parallel(
        self,
        inputs: list[_ScreenshotCaptureInput],
        *,
        parallelism: int,
    ) -> list[ParallelOutcome[bytes | None]]:
        def run_capture() -> list[ParallelOutcome[bytes | None]]:
            return asyncio.run(
                self._capture_screenshot_inputs_parallel_async(
                    inputs,
                    parallelism=parallelism,
                )
            )

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return run_capture()

        with ThreadPoolExecutor(max_workers=1) as executor:
            return executor.submit(run_capture).result()

    async def _capture_screenshot_inputs_parallel_async(
        self,
        inputs: list[_ScreenshotCaptureInput],
        *,
        parallelism: int,
    ) -> list[ParallelOutcome[bytes | None]]:
        try:
            from playwright.async_api import async_playwright
        except ImportError:
            exc = RuntimeError(
                "playwright is not installed. "
                "Install it with: pip install playwright && playwright install chromium"
            )
            return [ParallelOutcome(error=exc) for _ in inputs]

        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(
                    headless=True,
                    args=["--disable-dev-shm-usage"],
                )
                try:
                    semaphore = asyncio.Semaphore(parallelism)

                    async def capture_one(
                        item: _ScreenshotCaptureInput,
                    ) -> ParallelOutcome[bytes | None]:
                        async with semaphore:
                            try:
                                image_bytes = await self._capture_screenshot_async(
                                    item.url,
                                    browser=browser,
                                )
                                return ParallelOutcome(value=image_bytes)
                            except Exception as exc:
                                return ParallelOutcome(error=exc)

                    return await asyncio.gather(*(capture_one(item) for item in inputs))
                finally:
                    await browser.close()
        except Exception as exc:
            logger.warning("Shared screenshot browser launch failed: %s", exc)
            return [ParallelOutcome(error=exc) for _ in inputs]

    async def _capture_screenshot_async(self, url: str, *, browser) -> bytes | None:
        url = self._validate_screenshot_url(url)
        try:
            return await self._capture_screenshot_with_async_browser(url, browser)
        except Exception as exc:
            logger.warning("Screenshot capture failed for %s: %s", url, exc)
            return None

    async def _capture_screenshot_with_async_browser(self, url: str, browser) -> bytes | None:
        cfg = fast_domain_config.assets
        timeout_ms = cfg.screenshot_timeout_seconds * 1000
        width = cfg.screenshot_viewport_width
        height = cfg.screenshot_viewport_height
        context = None
        try:
            context = await browser.new_context(
                viewport={"width": width, "height": height},
                permissions=[],
                service_workers="block",
            )
            page = await context.new_page()

            fetch_budget = self._make_screenshot_fetch_budget()
            await page.route(
                "**/*",
                lambda route, request: self._handle_screenshot_route_async(
                    route,
                    request,
                    fetch_budget=fetch_budget,
                ),
            )
            await page.goto(url, timeout=timeout_ms, wait_until="networkidle")
            image_bytes = await page.screenshot(type="png", full_page=False)
            return image_bytes
        except Exception as exc:
            logger.warning("Screenshot capture failed for %s: %s", url, exc)
            return None
        finally:
            if context is not None:
                await context.close()

    def _capture_screenshot(self, url: str, *, browser=None) -> bytes | None:
        """Capture a page screenshot via Playwright. Returns PNG bytes or None on failure."""
        url = self._validate_screenshot_url(url)

        if browser is not None:
            return self._capture_screenshot_with_browser(url, browser)

        try:
            with self._open_screenshot_browser() as owned_browser:
                return self._capture_screenshot_with_browser(url, owned_browser)
        except RuntimeError as exc:
            if "playwright is not installed" in str(exc):
                raise
            logger.warning("Screenshot capture failed for %s: %s", url, exc)
            return None
        except Exception as exc:
            logger.warning("Screenshot capture failed for %s: %s", url, exc)
            return None

    @contextmanager
    def _open_screenshot_browser(self) -> Iterator[object]:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise RuntimeError(
                "playwright is not installed. "
                "Install it with: pip install playwright && playwright install chromium"
            )

        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=["--disable-dev-shm-usage"],
            )
            try:
                yield browser
            finally:
                browser.close()

    def _capture_screenshot_with_browser(self, url: str, browser) -> bytes | None:
        cfg = fast_domain_config.assets
        timeout_ms = cfg.screenshot_timeout_seconds * 1000
        width = cfg.screenshot_viewport_width
        height = cfg.screenshot_viewport_height
        context = None
        try:
            context = browser.new_context(
                viewport={"width": width, "height": height},
                permissions=[],
                service_workers="block",
            )
            page = context.new_page()

            fetch_budget = self._make_screenshot_fetch_budget()
            page.route(
                "**/*",
                lambda route, request: self._handle_screenshot_route(
                    route,
                    request,
                    fetch_budget=fetch_budget,
                ),
            )
            page.goto(url, timeout=timeout_ms, wait_until="networkidle")
            image_bytes = page.screenshot(type="png", full_page=False)
            return image_bytes
        except Exception as exc:
            logger.warning("Screenshot capture failed for %s: %s", url, exc)
            return None
        finally:
            if context is not None:
                context.close()

    def _handle_screenshot_route(
        self,
        route: Any,
        request: Any,
        *,
        fetch_budget: _OutboundFetchBudget | None = None,
    ) -> None:
        if not self._should_allow_screenshot_request(
            request.url,
            request.resource_type,
            fetch_budget=fetch_budget,
        ):
            route.abort()
            return

        try:
            self._fulfill_screenshot_route(route, request)
        except Exception as exc:
            logger.warning("Screenshot route fetch blocked for %s: %s", request.url, exc)
            route.abort()

    async def _handle_screenshot_route_async(
        self,
        route: Any,
        request: Any,
        *,
        fetch_budget: _OutboundFetchBudget | None = None,
    ) -> None:
        if not self._should_allow_screenshot_request(
            request.url,
            request.resource_type,
            fetch_budget=fetch_budget,
        ):
            await route.abort()
            return

        try:
            await self._fulfill_screenshot_route_async(route, request)
        except Exception as exc:
            logger.warning("Screenshot route fetch blocked for %s: %s", request.url, exc)
            await route.abort()

    def _fulfill_screenshot_route(self, route: Any, request: Any) -> None:
        method = str(request.method).upper()
        if method not in _SCREENSHOT_ROUTE_METHODS:
            route.abort()
            return

        cfg = fast_domain_config.assets
        with build_guarded_httpx_client(
            timeout=cfg.screenshot_timeout_seconds,
            follow_redirects=False,
            allow_private_networks=cfg.external_fetch_allow_private_networks,
        ) as client:
            with client.stream(
                method,
                request.url,
                headers=self._screenshot_request_headers(request.headers),
            ) as response:
                body = b""
                if method != "HEAD":
                    body = self._read_screenshot_route_body(
                        response,
                        max_bytes=cfg.external_fetch_max_response_bytes,
                    )
                route.fulfill(
                    status=response.status_code,
                    headers=self._screenshot_response_headers(response.headers),
                    body=body,
                )

    async def _fulfill_screenshot_route_async(self, route: Any, request: Any) -> None:
        method = str(request.method).upper()
        if method not in _SCREENSHOT_ROUTE_METHODS:
            await route.abort()
            return

        cfg = fast_domain_config.assets
        async with build_guarded_async_httpx_client(
            timeout=cfg.screenshot_timeout_seconds,
            follow_redirects=False,
            allow_private_networks=cfg.external_fetch_allow_private_networks,
        ) as client:
            async with client.stream(
                method,
                request.url,
                headers=self._screenshot_request_headers(request.headers),
            ) as response:
                body = b""
                if method != "HEAD":
                    body = await self._read_screenshot_route_body_async(
                        response,
                        max_bytes=cfg.external_fetch_max_response_bytes,
                    )
                await route.fulfill(
                    status=response.status_code,
                    headers=self._screenshot_response_headers(response.headers),
                    body=body,
                )

    @staticmethod
    def _screenshot_request_headers(headers: Mapping[str, str]) -> dict[str, str]:
        return {
            key: value
            for key, value in headers.items()
            if key.lower() in _SCREENSHOT_REQUEST_HEADER_ALLOWLIST
        }

    @staticmethod
    def _screenshot_response_headers(headers: Mapping[str, str]) -> dict[str, str]:
        return {
            key: str(value)
            for key, value in headers.items()
            if key.lower() not in _SCREENSHOT_RESPONSE_HEADER_BLOCKLIST
        }

    @staticmethod
    def _read_screenshot_route_body(
        response: httpx.Response,
        *,
        max_bytes: int,
    ) -> bytes:
        chunks: list[bytes] = []
        total_size = 0
        for chunk in response.iter_bytes(chunk_size=64 * 1024):
            if not chunk:
                continue
            total_size += len(chunk)
            if total_size > max_bytes:
                raise ValueError("screenshot route response exceeds max size")
            chunks.append(chunk)
        return b"".join(chunks)

    @staticmethod
    async def _read_screenshot_route_body_async(
        response: httpx.Response,
        *,
        max_bytes: int,
    ) -> bytes:
        chunks: list[bytes] = []
        total_size = 0
        async for chunk in response.aiter_bytes(chunk_size=64 * 1024):
            if not chunk:
                continue
            total_size += len(chunk)
            if total_size > max_bytes:
                raise ValueError("screenshot route response exceeds max size")
            chunks.append(chunk)
        return b"".join(chunks)

    def _validate_screenshot_url(self, url: str) -> str:
        return validate_external_fetch_url(
            url,
            allowed_hosts=fast_domain_config.assets.external_fetch_allowed_hosts,
            allow_private_networks=(
                fast_domain_config.assets.external_fetch_allow_private_networks
            ),
        )

    def _should_allow_screenshot_request(
        self,
        url: str,
        resource_type: str,
        *,
        fetch_budget: _OutboundFetchBudget | None = None,
    ) -> bool:
        blocked_types = set(fast_domain_config.assets.screenshot_blocked_resource_types)
        if resource_type in blocked_types:
            return False

        if fetch_budget is not None and not fetch_budget.has_remaining():
            return False

        try:
            self._validate_screenshot_url(url)
        except ValueError:
            return False
        if fetch_budget is not None and not fetch_budget.try_acquire():
            return False
        return True

    @staticmethod
    def _make_screenshot_fetch_budget() -> _OutboundFetchBudget:
        return _OutboundFetchBudget(
            fast_domain_config.assets.screenshot_outbound_fetch_limit
        )

    def _save_screenshot(self, link: AssetItemLinkModel, image_bytes: bytes) -> str:
        """Save screenshot bytes to disk. Returns the relative storage path."""
        storage_path, _ = save_or_overwrite_asset_file(
            existing_path=link.screenshot_storage_path,
            upload_root=self.upload_root,
            group="link",
            filename=f"link_screenshot_{link.asset_item_id}.png",
            content=image_bytes,
        )
        return storage_path
