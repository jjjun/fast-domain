"""Link asset screenshot sync service."""

from __future__ import annotations

import asyncio
import logging
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping, Optional

import httpx
from sqlalchemy.orm import Session

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_link import (
    AssetItemLinkModel,
    ScreenshotSyncStatus,
)
from fast_domain.assets.repositories.asset_item import SyncAssetItemRepository
from fast_domain.assets.services._balanced_batch_mixin import BalancedBatchMixin
from fast_domain.assets.services.asset_job_log_service import record_asset_job_outcome
from fast_domain.assets.services.bounded_parallel import (
    ParallelOutcome,
    normalize_parallelism,
)
from fast_domain.assets.services.candidate_query import (
    apply_retryable_mode_filters,
    find_soft_deleted_asset_ids,
)
from fast_domain.assets.services.retry_policy import (
    mark_retry_failure,
    mark_retry_success,
)
from fast_domain.assets.services.retryable_kinds import RETRYABLE_KINDS, RetryableKind
from fast_domain.assets.services.screenshot_capture_client import (
    PlaywrightScreenshotCaptureClient,
    ScreenshotCaptureClient,
    ScreenshotCaptureInput,
)
from fast_domain.assets.services.storage_helpers import save_or_overwrite_asset_file
from fast_domain.assets.services.sync_item_persistence import (
    commit_and_return,
    rollback_mark_failure_and_return,
)
from fast_domain.config import config as fast_domain_config
from fast_domain.egress.config import EGRESS_PROFILE_ASSETS
from fast_domain.egress.deadline import ExternalFetchDeadline
from fast_domain.egress.httpx_client import (
    build_guarded_async_httpx_client,
    build_guarded_httpx_client,
)
from fast_domain.egress.proxy import ProxyRequiredError
from fast_domain.egress.url_guard import validate_external_fetch_url
from fast_domain.redaction import redact_url_userinfo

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


class LinkScreenshotSyncService(BalancedBatchMixin[AssetItemLinkModel, ScreenshotSyncResult]):
    """Capture and store page screenshots for link assets using Playwright."""

    RETRYABLE_KIND = RETRYABLE_KINDS[RetryableKind.LINK_SCREENSHOT_SYNC]

    def __init__(
        self,
        session: Session,
        *,
        upload_root: Optional[Path] = None,
        capture_client: ScreenshotCaptureClient | None = None,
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
        self.capture_client = capture_client or PlaywrightScreenshotCaptureClient()

    def sync_screenshot(
        self,
        link_asset_id: int,
        *,
        force: bool = False,
        source: str = "manual",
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
        return self._sync_screenshot_model(link, force=force, source=source)

    def _sync_screenshot_model(
        self,
        link: AssetItemLinkModel,
        *,
        force: bool = False,
        source: str = "manual",
        browser=None,
    ) -> ScreenshotSyncResult:
        """Sync screenshot using an already-loaded AssetItemLinkModel."""
        link_asset_id = link.asset_item_id

        if link.screenshot_sync_status == ScreenshotSyncStatus.MANUAL and not force:
            return ScreenshotSyncResult(link_asset_id, "skipped_manual")

        if not fast_domain_config.assets.screenshot_enabled:
            return ScreenshotSyncResult(link_asset_id, "skipped_disabled")

        if not link.url:
            self._mark_screenshot_failed(link, message="No URL", source=source)
            return commit_and_return(
                self.session,
                ScreenshotSyncResult(link_asset_id, "failed", "No URL"),
            )

        try:
            self._mark_screenshot_started(link)
            image_bytes = self._capture_screenshot(link.url, browser=browser)
            if image_bytes is None:
                self._mark_screenshot_failed(
                    link, message="Screenshot capture failed", source=source
                )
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
                attempted_at_column=self.RETRYABLE_KIND.attempted_at_column,
                retry_count_column=self.RETRYABLE_KIND.retry_count_column,
            )
            record_asset_job_outcome(
                self.session,
                asset_item_id=link_asset_id,
                kind="link_screenshot_sync",
                status="succeeded",
                source=source,
                started_at=self.RETRYABLE_KIND.read_value(
                    link,
                    self.RETRYABLE_KIND.attempted_at_column,
                ),
                finished_at=link.screenshot_synced_at,
            )
            return commit_and_return(
                self.session,
                ScreenshotSyncResult(link_asset_id, "synced"),
            )
        except ProxyRequiredError:
            # An operator misconfiguration, not a per-asset capture failure.
            # Marking it as one would consume screenshot_retry_count for every
            # link and permanently disable them after failed_max_retries.
            raise
        except Exception as exc:
            return rollback_mark_failure_and_return(
                self.session,
                exc,
                logger=logger,
                log_message="Screenshot sync failed for asset %d: %s",
                log_args=(link_asset_id, exc),
                mark_failure=lambda err: self._mark_screenshot_failed(
                    link, message=str(err), source=source
                ),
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
        source: str = "manual",
    ) -> list[ScreenshotSyncResult]:
        """Sync screenshots for multiple link assets."""
        if asset_ids:
            link_models = self._query_by_asset_ids(asset_ids)
            active_asset_ids = {link.asset_item_id for link in link_models}
            missing_asset_ids = [
                asset_id for asset_id in asset_ids if asset_id not in active_asset_ids
            ]
            deleted_asset_ids = find_soft_deleted_asset_ids(
                self.session,
                missing_asset_ids,
                AssetType.LINK,
            )
            results = self._sync_screenshot_models(
                link_models,
                force=force,
                source=source,
            )
            results.extend(
                ScreenshotSyncResult(asset_id, "skipped_deleted")
                for asset_id in asset_ids
                if asset_id in deleted_asset_ids
            )
            results.extend(
                ScreenshotSyncResult(asset_id, "not_found")
                for asset_id in missing_asset_ids
                if asset_id not in deleted_asset_ids
            )
            return results

        link_models = self._query_sync_candidates(
            mode=mode,
            limit=limit,
            force=force,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
        )
        return self._sync_screenshot_models(link_models, force=force, source=source)

    def _list_candidates(self, mode: str, limit: int) -> list[AssetItemLinkModel]:
        return self._query_sync_candidates(mode=mode, limit=limit)

    def _process_one(
        self, item: AssetItemLinkModel, *, force: bool = False, source: str = "manual"
    ) -> ScreenshotSyncResult:
        return self._sync_screenshot_model(item, force=force, source=source)

    def sync_screenshots_balanced(
        self, *, limit: int, force: bool = False, source: str = "manual"
    ) -> list[ScreenshotSyncResult]:
        """Sync screenshots using a balanced mix of new and stale candidates."""
        from fast_domain.utils.fetch import fetch_balanced

        link_models = fetch_balanced(
            new_fn=lambda n: self._list_candidates("new", n),
            stale_fn=lambda n: self._list_candidates("stale", n),
            limit=limit,
        )
        return self._sync_screenshot_models(link_models, force=force, source=source)

    def _query_by_asset_ids(self, asset_ids: list[int]) -> list[AssetItemLinkModel]:
        return (
            self.session.query(AssetItemLinkModel)
            .join(AssetItemModel, AssetItemModel.id == AssetItemLinkModel.asset_item_id)
            .filter(AssetItemModel.deleted_at.is_(None))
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
            .join(AssetItemModel, AssetItemModel.id == AssetItemLinkModel.asset_item_id)
            .filter(AssetItemModel.deleted_at.is_(None))
        )
        query = apply_retryable_mode_filters(
            query,
            mode=mode,
            status_column=self.RETRYABLE_KIND.status_column,
            new_status=ScreenshotSyncStatus.NONE,
            failed_statuses=self.RETRYABLE_KIND.failed_statuses,
            attempted_at_column=self.RETRYABLE_KIND.attempted_at_column,
            retry_count_column=self.RETRYABLE_KIND.retry_count_column,
            disabled_at_column=self.RETRYABLE_KIND.disabled_at_column,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
            force=force,
            stale_status=ScreenshotSyncStatus.SYNCED,
            stale_at_column=AssetItemLinkModel.screenshot_synced_at,
            stale_after_hours=fast_domain_config.assets.screenshot_stale_after_hours,
            all_excluded_statuses={ScreenshotSyncStatus.MANUAL},
        )

        query = query.order_by(
            self.RETRYABLE_KIND.attempted_at_column.asc().nulls_first(),
            AssetItemLinkModel.asset_item_id.asc(),
        )

        if limit is not None:
            query = query.limit(limit)

        return query.all()

    def _mark_screenshot_started(self, link: AssetItemLinkModel) -> None:
        self.RETRYABLE_KIND.write_value(
            link,
            self.RETRYABLE_KIND.attempted_at_column,
            datetime.now(timezone.utc),
        )
        self.session.commit()

    def _sync_screenshot_models(
        self,
        link_models: list[AssetItemLinkModel],
        *,
        force: bool = False,
        source: str = "manual",
    ) -> list[ScreenshotSyncResult]:
        if not any(self._needs_screenshot_capture(link, force=force) for link in link_models):
            return [
                self._sync_screenshot_model(link, force=force, source=source)
                for link in link_models
            ]

        parallelism = normalize_parallelism(fast_domain_config.assets.screenshot_parallelism)
        return self._sync_screenshot_models_with_parallel_capture(
            link_models,
            force=force,
            parallelism=parallelism,
            source=source,
        )

    def _sync_screenshot_models_with_parallel_capture(
        self,
        link_models: list[AssetItemLinkModel],
        *,
        force: bool,
        parallelism: int,
        source: str = "manual",
    ) -> list[ScreenshotSyncResult]:
        capture_targets = [
            link
            for link in link_models
            if self._needs_screenshot_capture(link, force=force)
        ]
        capture_inputs = [
            ScreenshotCaptureInput(asset_id=link.asset_item_id, url=link.url)
            for link in capture_targets
        ]
        for link in capture_targets:
            self._mark_screenshot_started(link)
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
                results.append(self._sync_screenshot_model(link, force=force, source=source))
                continue
            results.append(
                self._sync_screenshot_model_with_capture_outcome(
                    link,
                    outcome,
                    force=force,
                    source=source,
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

    def _mark_screenshot_failed(
        self,
        link: AssetItemLinkModel,
        *,
        message: str,
        source: str = "manual",
    ) -> None:
        link.screenshot_sync_status = ScreenshotSyncStatus.FAILED
        mark_retry_failure(
            link,
            attempted_at_column=self.RETRYABLE_KIND.attempted_at_column,
            retry_count_column=self.RETRYABLE_KIND.retry_count_column,
        )
        record_asset_job_outcome(
            self.session,
            asset_item_id=link.asset_item_id,
            kind="link_screenshot_sync",
            status="failed",
            source=source,
            detail={
                "error": message,
                "retry_count": self.RETRYABLE_KIND.read_value(
                    link,
                    self.RETRYABLE_KIND.retry_count_column,
                ),
            },
            started_at=self.RETRYABLE_KIND.read_value(
                link,
                self.RETRYABLE_KIND.attempted_at_column,
            ),
            finished_at=self.RETRYABLE_KIND.read_value(
                link,
                self.RETRYABLE_KIND.attempted_at_column,
            ),
        )

    def _sync_screenshot_model_with_capture_outcome(
        self,
        link: AssetItemLinkModel,
        outcome: ParallelOutcome[bytes | None],
        *,
        force: bool = False,
        source: str = "manual",
    ) -> ScreenshotSyncResult:
        link_asset_id = link.asset_item_id

        if link.screenshot_sync_status == ScreenshotSyncStatus.MANUAL and not force:
            return ScreenshotSyncResult(link_asset_id, "skipped_manual")

        if not fast_domain_config.assets.screenshot_enabled:
            return ScreenshotSyncResult(link_asset_id, "skipped_disabled")

        if not link.url:
            self._mark_screenshot_failed(link, message="No URL", source=source)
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
                mark_failure=lambda err: self._mark_screenshot_failed(
                    link, message=str(err), source=source
                ),
                result_factory=lambda error: ScreenshotSyncResult(
                    link_asset_id,
                    "failed",
                    str(error),
                ),
            )

        image_bytes = outcome.value
        if image_bytes is None:
            self._mark_screenshot_failed(
                link, message="Screenshot capture failed", source=source
            )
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
                attempted_at_column=self.RETRYABLE_KIND.attempted_at_column,
                retry_count_column=self.RETRYABLE_KIND.retry_count_column,
            )
            record_asset_job_outcome(
                self.session,
                asset_item_id=link_asset_id,
                kind="link_screenshot_sync",
                status="succeeded",
                source=source,
                started_at=self.RETRYABLE_KIND.read_value(
                    link,
                    self.RETRYABLE_KIND.attempted_at_column,
                ),
                finished_at=link.screenshot_synced_at,
            )
            return commit_and_return(
                self.session,
                ScreenshotSyncResult(link_asset_id, "synced"),
            )
        except ProxyRequiredError:
            # An operator misconfiguration, not a per-asset capture failure.
            # Marking it as one would consume screenshot_retry_count for every
            # link and permanently disable them after failed_max_retries.
            raise
        except Exception as exc:
            return rollback_mark_failure_and_return(
                self.session,
                exc,
                logger=logger,
                log_message="Screenshot sync failed for asset %d: %s",
                log_args=(link_asset_id, exc),
                mark_failure=lambda err: self._mark_screenshot_failed(
                    link, message=str(err), source=source
                ),
                result_factory=lambda error: ScreenshotSyncResult(
                    link_asset_id,
                    "failed",
                    str(error),
                ),
            )

    def _capture_screenshot_inputs_parallel(
        self,
        inputs: list[ScreenshotCaptureInput],
        *,
        parallelism: int,
    ) -> list[ParallelOutcome[bytes | None]]:
        return self.capture_client.capture_parallel(inputs, parallelism=parallelism)

    def _capture_screenshot(self, url: str, *, browser=None) -> bytes | None:
        """Capture a page screenshot via Playwright. Returns PNG bytes or None on failure."""
        if browser is not None:
            return self._capture_screenshot_with_browser(url, browser)
        return self.capture_client.capture(url, browser=browser)

    @contextmanager
    def _open_screenshot_browser(self) -> Iterator[object]:
        with self.capture_client.open_browser() as browser:
            yield browser

    def _capture_screenshot_with_browser(self, url: str, browser) -> bytes | None:
        return self.capture_client.capture_with_browser(url, browser)

    def _handle_screenshot_route(self, route: Any, request: Any) -> None:
        if not self._should_allow_screenshot_request(
            request.url,
            request.resource_type,
        ):
            route.abort()
            return

        try:
            self._fulfill_screenshot_route(route, request)
        except Exception as exc:
            logger.warning(
                "Screenshot route fetch blocked for %s: %s",
                redact_url_userinfo(request.url),
                redact_url_userinfo(str(exc)),
            )
            route.abort()

    async def _handle_screenshot_route_async(self, route: Any, request: Any) -> None:
        if not self._should_allow_screenshot_request(
            request.url,
            request.resource_type,
        ):
            await route.abort()
            return

        try:
            await self._fulfill_screenshot_route_async(route, request)
        except Exception as exc:
            logger.warning(
                "Screenshot route fetch blocked for %s: %s",
                redact_url_userinfo(request.url),
                redact_url_userinfo(str(exc)),
            )
            await route.abort()

    def _fulfill_screenshot_route(self, route: Any, request: Any) -> None:
        method = str(request.method).upper()
        if method not in _SCREENSHOT_ROUTE_METHODS:
            route.abort()
            return

        cfg = fast_domain_config.assets
        deadline = ExternalFetchDeadline(cfg.external_fetch_deadline_seconds)
        deadline.check()
        with build_guarded_httpx_client(
            profile=EGRESS_PROFILE_ASSETS,
            timeout=deadline.httpx_timeout(cfg.screenshot_timeout_seconds),
            follow_redirects=False,
            allow_private_networks=cfg.external_fetch_allow_private_networks,
        ) as client:
            deadline.check()
            with client.stream(
                method,
                request.url,
                headers=self._screenshot_request_headers(request.headers),
            ) as response:
                deadline.check()
                body = b""
                if method != "HEAD":
                    body = self._read_screenshot_route_body(
                        response,
                        max_bytes=cfg.external_fetch_max_response_bytes,
                        deadline=deadline,
                    )
                route.fulfill(
                    status=response.status_code,
                    headers=self._screenshot_response_headers(response.headers),
                    body=body,
                )

    async def _fulfill_screenshot_route_async(self, route: Any, request: Any) -> None:
        cfg = fast_domain_config.assets
        deadline = ExternalFetchDeadline(cfg.external_fetch_deadline_seconds)
        try:
            async with asyncio.timeout_at(deadline.expires_at):
                await self._fulfill_screenshot_route_async_with_deadline(
                    route,
                    request,
                    deadline=deadline,
                )
        except TimeoutError as exc:
            raise httpx.TimeoutException(
                f"screenshot route exceeded its {deadline.timeout_seconds:g} second deadline"
            ) from exc

    async def _fulfill_screenshot_route_async_with_deadline(
        self,
        route: Any,
        request: Any,
        *,
        deadline: ExternalFetchDeadline,
    ) -> None:
        method = str(request.method).upper()
        if method not in _SCREENSHOT_ROUTE_METHODS:
            await route.abort()
            return

        cfg = fast_domain_config.assets
        deadline.check()
        async with build_guarded_async_httpx_client(
            profile=EGRESS_PROFILE_ASSETS,
            timeout=deadline.httpx_timeout(cfg.screenshot_timeout_seconds),
            follow_redirects=False,
            allow_private_networks=cfg.external_fetch_allow_private_networks,
        ) as client:
            deadline.check()
            async with client.stream(
                method,
                request.url,
                headers=self._screenshot_request_headers(request.headers),
            ) as response:
                deadline.check()
                body = b""
                if method != "HEAD":
                    body = await self._read_screenshot_route_body_async(
                        response,
                        max_bytes=cfg.external_fetch_max_response_bytes,
                        deadline=deadline,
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
        deadline: ExternalFetchDeadline | None = None,
    ) -> bytes:
        chunks: list[bytes] = []
        total_size = 0
        for chunk in response.iter_bytes(chunk_size=None):
            if deadline is not None:
                deadline.check()
            if not chunk:
                continue
            total_size += len(chunk)
            if total_size > max_bytes:
                raise ValueError("screenshot route response exceeds max size")
            chunks.append(chunk)
        if deadline is not None:
            deadline.check()
        return b"".join(chunks)

    @staticmethod
    async def _read_screenshot_route_body_async(
        response: httpx.Response,
        *,
        max_bytes: int,
        deadline: ExternalFetchDeadline | None = None,
    ) -> bytes:
        chunks: list[bytes] = []
        total_size = 0
        async for chunk in response.aiter_bytes():
            if deadline is not None:
                deadline.check()
            if not chunk:
                continue
            total_size += len(chunk)
            if total_size > max_bytes:
                raise ValueError("screenshot route response exceeds max size")
            chunks.append(chunk)
        if deadline is not None:
            deadline.check()
        return b"".join(chunks)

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
        storage_path, _ = save_or_overwrite_asset_file(
            existing_path=link.screenshot_storage_path,
            upload_root=self.upload_root,
            group="link",
            filename=f"link_screenshot_{link.asset_item_id}.png",
            content=image_bytes,
        )
        return storage_path
