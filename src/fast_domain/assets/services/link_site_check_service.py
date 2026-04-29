"""Link asset site health check service."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
from sqlalchemy.orm import Session, joinedload

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel, SiteCheckStatus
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


class SiteCheckResult:
    """Result of a single site health check attempt."""

    def __init__(self, asset_id: int, status: str, http_status: Optional[int] = None, message: str = ""):
        self.asset_id = asset_id
        self.status = status
        self.http_status = http_status
        self.message = message


class LinkSiteCheckService(BalancedBatchMixin[AssetItemLinkModel, SiteCheckResult]):
    """Check whether link asset URLs are reachable."""

    def __init__(self, session: Session):
        self.session = session
        self.asset_repo = SyncAssetItemRepository(AssetItemModel, session=session)

    def check_site(
        self,
        link_asset_id: int,
        *,
        force: bool = False,
    ) -> SiteCheckResult:
        """Check site health for a single link asset."""
        asset = self.asset_repo.get_by_id(link_asset_id)
        if asset is None or asset.type != AssetType.LINK:
            return SiteCheckResult(link_asset_id, "not_found")
        link = asset.link
        if link is None:
            return SiteCheckResult(link_asset_id, "not_found")
        return self._check_link_model(link, force=force)

    def _check_link_model(
        self,
        link: AssetItemLinkModel,
        *,
        force: bool = False,
    ) -> SiteCheckResult:
        """Run health check using an already-loaded AssetItemLinkModel."""
        link_asset_id = link.asset_item_id

        if not link.url:
            link.site_check_status = SiteCheckStatus.ERROR
            mark_retry_failure(
                link,
                attempted_at_attr="site_check_attempted_at",
                retry_count_attr="site_check_retry_count",
            )
            self.session.commit()
            return SiteCheckResult(link_asset_id, "error", message="No URL")

        try:
            http_status, check_status = self._fetch_status(link.url)
            link.site_check_status = check_status
            link.site_checked_at = datetime.now(timezone.utc)
            link.site_check_http_status = http_status
            if check_status in {SiteCheckStatus.OK, SiteCheckStatus.REDIRECT}:
                mark_retry_success(
                    link,
                    attempted_at_attr="site_check_attempted_at",
                    retry_count_attr="site_check_retry_count",
                )
            else:
                mark_retry_failure(
                    link,
                    attempted_at_attr="site_check_attempted_at",
                    retry_count_attr="site_check_retry_count",
                )
            self.session.commit()
            return SiteCheckResult(link_asset_id, check_status.value, http_status)
        except Exception as exc:
            self.session.rollback()
            logger.error("Site check failed for asset %d: %s", link_asset_id, exc)
            try:
                link.site_check_status = SiteCheckStatus.ERROR
                link.site_checked_at = datetime.now(timezone.utc)
                mark_retry_failure(
                    link,
                    attempted_at_attr="site_check_attempted_at",
                    retry_count_attr="site_check_retry_count",
                )
                self.session.commit()
            except Exception:
                self.session.rollback()
            return SiteCheckResult(
                link_asset_id,
                "error",
                message=self._sanitize_site_check_exception(exc),
            )

    @staticmethod
    def _sanitize_site_check_exception(exc: Exception) -> str:
        if isinstance(exc, ValueError):
            return "invalid_url"
        if isinstance(exc, httpx.TimeoutException):
            return "timeout"
        if isinstance(exc, httpx.RequestError):
            return "connection_error"
        return "site_check_error"

    def _fetch_status(self, url: str) -> tuple[Optional[int], SiteCheckStatus]:
        """Issue an HTTP HEAD request and return (http_status_code, SiteCheckStatus)."""
        timeout = fast_domain_config.assets.site_check_timeout_seconds
        url = validate_external_fetch_url(
            url,
            allowed_hosts=fast_domain_config.assets.external_fetch_allowed_hosts,
            allow_private_networks=fast_domain_config.assets.external_fetch_allow_private_networks,
        )
        try:
            with httpx.Client(
                follow_redirects=False,
                timeout=timeout,
            ) as client:
                response = client.head(url)

            code = response.status_code
            if 200 <= code < 300:
                return code, SiteCheckStatus.OK
            if 300 <= code < 400:
                return code, SiteCheckStatus.REDIRECT
            return code, SiteCheckStatus.ERROR
        except httpx.TimeoutException:
            return None, SiteCheckStatus.TIMEOUT
        except Exception as exc:
            raise exc

    def check_sites(
        self,
        *,
        mode: str = "new",
        asset_ids: list[int] | None = None,
        limit: int | None = None,
        force: bool = False,
        retry_after_days: int | None = None,
        max_retries: int | None = None,
    ) -> list[SiteCheckResult]:
        """Check site health for multiple link assets."""
        if asset_ids:
            link_models = self._query_by_asset_ids(asset_ids)
            return [self._check_link_model(lm, force=force) for lm in link_models]

        link_models = self._query_check_candidates(
            mode=mode,
            limit=limit,
            force=force,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
        )
        return [self._check_link_model(lm, force=force) for lm in link_models]

    def _list_candidates(self, mode: str, limit: int) -> list[AssetItemLinkModel]:
        return self._query_check_candidates(mode=mode, limit=limit)

    def _process_one(self, item: AssetItemLinkModel, *, force: bool = False) -> SiteCheckResult:
        return self._check_link_model(item, force=force)

    def check_sites_balanced(self, *, limit: int, force: bool = False) -> list[SiteCheckResult]:
        """Check site health using a balanced mix of new and stale candidates."""
        return self.process_balanced(limit=limit, force=force)

    def _query_by_asset_ids(self, asset_ids: list[int]) -> list[AssetItemLinkModel]:
        return (
            self.session.query(AssetItemLinkModel)
            .options(joinedload(AssetItemLinkModel.asset_item))
            .filter(AssetItemLinkModel.asset_item_id.in_(asset_ids))
            .all()
        )

    def _query_check_candidates(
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
            query = query.filter(AssetItemLinkModel.site_check_status == SiteCheckStatus.UNKNOWN)
        elif mode == "failed":
            query = query.filter(AssetItemLinkModel.site_check_status.in_([
                SiteCheckStatus.ERROR, SiteCheckStatus.TIMEOUT,
            ]))
            policy = build_failed_retry_policy(
                retry_after_days=retry_after_days,
                max_retries=max_retries,
                force=force,
            )
            query = apply_failed_retry_filters(
                query,
                attempted_at_column=AssetItemLinkModel.site_check_attempted_at,
                retry_count_column=AssetItemLinkModel.site_check_retry_count,
                disabled_at_column=AssetItemLinkModel.site_check_disabled_at,
                policy=policy,
            )
        elif mode == "stale":
            stale_hours = fast_domain_config.assets.site_check_stale_after_hours
            cutoff = datetime.now(timezone.utc) - timedelta(hours=stale_hours)
            query = query.filter(
                AssetItemLinkModel.site_checked_at < cutoff,
            )
        elif mode == "all":
            pass  # no additional filter
        else:
            raise ValueError(f"Invalid mode: {mode}. Must be one of: new, failed, stale, all")

        if limit is not None:
            query = query.limit(limit)

        return query.all()
