"""Link asset site health check service."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

import httpx
from sqlalchemy.orm import Session

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_link import (
    AssetItemLinkModel,
    SiteCheckStatus,
)
from fast_domain.assets.repositories.asset_item import SyncAssetItemRepository
from fast_domain.assets.services._balanced_batch_mixin import BalancedBatchMixin
from fast_domain.assets.services.asset_job_log_service import record_asset_job_outcome
from fast_domain.assets.services.bounded_parallel import (
    normalize_parallelism,
    run_bounded_in_order,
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
from fast_domain.assets.services.sync_item_persistence import (
    commit_and_return,
    rollback_mark_failure_and_return,
)
from fast_domain.config import config as fast_domain_config
from fast_domain.egress.config import EGRESS_PROFILE_ASSETS
from fast_domain.egress.deadline import ExternalFetchDeadline
from fast_domain.egress.httpx_client import build_guarded_httpx_client
from fast_domain.egress.proxy import ProxyRequiredError
from fast_domain.egress.url_guard import validate_external_fetch_url

logger = logging.getLogger(__name__)


class SiteCheckResult:
    """Result of a single site health check attempt."""

    def __init__(self, asset_id: int, status: str, http_status: Optional[int] = None, message: str = ""):
        self.asset_id = asset_id
        self.status = status
        self.http_status = http_status
        self.message = message


@dataclass(frozen=True)
class _SiteCheckInput:
    url: str


class LinkSiteCheckService(BalancedBatchMixin[AssetItemLinkModel, SiteCheckResult]):
    """Check whether link asset URLs are reachable."""

    RETRYABLE_KIND = RETRYABLE_KINDS[RetryableKind.LINK_SITE_CHECK]

    def __init__(self, session: Session):
        self.session = session
        self.asset_repo = SyncAssetItemRepository(AssetItemModel, session=session)

    def check_site(
        self,
        link_asset_id: int,
        *,
        force: bool = False,
        source: str = "manual",
    ) -> SiteCheckResult:
        """Check site health for a single link asset."""
        asset = self.asset_repo.get_by_id(
            link_asset_id,
            options=SyncAssetItemRepository.type_detail_load_options(AssetType.LINK),
        )
        if asset is None or asset.type != AssetType.LINK:
            return SiteCheckResult(link_asset_id, "not_found")
        link = asset.link
        if link is None:
            return SiteCheckResult(link_asset_id, "not_found")
        return self._check_link_model(link, force=force, source=source)

    def _check_link_model(
        self,
        link: AssetItemLinkModel,
        *,
        force: bool = False,
        source: str = "manual",
    ) -> SiteCheckResult:
        """Run health check using an already-loaded AssetItemLinkModel."""
        link_asset_id = link.asset_item_id

        if not link.url:
            self._mark_site_check_error(link, message="No URL", source=source)
            return commit_and_return(
                self.session,
                SiteCheckResult(link_asset_id, "error", message="No URL"),
            )

        self._mark_site_check_started(link)
        try:
            http_status, check_status = self._fetch_status(link.url)
            return self._apply_site_check_success(
                link,
                http_status=http_status,
                check_status=check_status,
                source=source,
            )
        except ProxyRequiredError:
            # Not a per-link failure: recording it as one would bump every
            # link's retry counter and eventually disable them all.
            raise
        except Exception as exc:
            return self._apply_site_check_error(link, exc, source=source)

    @staticmethod
    def _sanitize_site_check_exception(exc: Exception) -> str:
        if isinstance(exc, ValueError):
            return "invalid_url"
        if isinstance(exc, httpx.TimeoutException):
            return "timeout"
        if isinstance(exc, httpx.RequestError):
            return "connection_error"
        return "site_check_error"

    def _mark_site_check_error(
        self,
        link: AssetItemLinkModel,
        *,
        message: str,
        checked_at: bool = False,
        source: str = "manual",
    ) -> None:
        link.site_check_status = SiteCheckStatus.ERROR
        if checked_at:
            link.site_checked_at = datetime.now(timezone.utc)
        mark_retry_failure(
            link,
            attempted_at_column=self.RETRYABLE_KIND.attempted_at_column,
            retry_count_column=self.RETRYABLE_KIND.retry_count_column,
        )
        record_asset_job_outcome(
            self.session,
            asset_item_id=link.asset_item_id,
            kind="link_site_check",
            status="failed",
            source=source,
            detail={
                "http_status": link.site_check_http_status,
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

    def _fetch_status(self, url: str) -> tuple[Optional[int], SiteCheckStatus]:
        """Issue an HTTP HEAD request and return (http_status_code, SiteCheckStatus)."""
        timeout = fast_domain_config.assets.site_check_timeout_seconds
        deadline = ExternalFetchDeadline(
            fast_domain_config.assets.external_fetch_deadline_seconds
        )
        deadline.check()
        url = validate_external_fetch_url(
            url,
            allowed_hosts=fast_domain_config.assets.external_fetch_allowed_hosts,
            allow_private_networks=fast_domain_config.assets.external_fetch_allow_private_networks,
        )
        try:
            with build_guarded_httpx_client(
                profile=EGRESS_PROFILE_ASSETS,
                follow_redirects=False,
                timeout=deadline.httpx_timeout(timeout),
                allow_private_networks=fast_domain_config.assets.external_fetch_allow_private_networks,
            ) as client:
                response = client.head(url)
                deadline.check()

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
        source: str = "manual",
    ) -> list[SiteCheckResult]:
        """Check site health for multiple link assets."""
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
            results = self._check_link_models(link_models, force=force, source=source)
            results.extend(
                SiteCheckResult(asset_id, "skipped_deleted")
                for asset_id in asset_ids
                if asset_id in deleted_asset_ids
            )
            results.extend(
                SiteCheckResult(asset_id, "not_found")
                for asset_id in missing_asset_ids
                if asset_id not in deleted_asset_ids
            )
            return results

        link_models = self._query_check_candidates(
            mode=mode,
            limit=limit,
            force=force,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
        )
        return self._check_link_models(link_models, force=force, source=source)

    def _list_candidates(self, mode: str, limit: int) -> list[AssetItemLinkModel]:
        return self._query_check_candidates(mode=mode, limit=limit)

    def _process_one(
        self, item: AssetItemLinkModel, *, force: bool = False, source: str = "manual"
    ) -> SiteCheckResult:
        return self._check_link_model(item, force=force, source=source)

    def check_sites_balanced(
        self, *, limit: int, force: bool = False, source: str = "manual"
    ) -> list[SiteCheckResult]:
        """Check site health using a balanced mix of new and stale candidates."""
        if normalize_parallelism(fast_domain_config.assets.site_check_parallelism) <= 1:
            return self.process_balanced(limit=limit, force=force, source=source)
        from fast_domain.utils.fetch import fetch_balanced

        candidates = fetch_balanced(
            new_fn=lambda n: self._list_candidates("new", n),
            stale_fn=lambda n: self._list_candidates("stale", n),
            limit=limit,
        )
        return self._check_link_models(candidates, force=force, source=source)

    def _check_link_models(
        self,
        link_models: list[AssetItemLinkModel],
        *,
        force: bool = False,
        source: str = "manual",
    ) -> list[SiteCheckResult]:
        parallelism = normalize_parallelism(fast_domain_config.assets.site_check_parallelism)
        if parallelism <= 1:
            return [
                self._check_link_model(link, force=force, source=source)
                for link in link_models
            ]

        fetch_items = [
            _SiteCheckInput(url=link.url)
            for link in link_models
            if link.url
        ]
        for link in link_models:
            if link.url:
                self._mark_site_check_started(link)
        outcomes = run_bounded_in_order(
            fetch_items,
            lambda item: self._fetch_status(item.url),
            max_workers=parallelism,
        )
        outcome_iter = iter(outcomes)
        results: list[SiteCheckResult] = []
        for link in link_models:
            if not link.url:
                results.append(self._check_link_model(link, force=force, source=source))
                continue
            outcome = next(outcome_iter)
            if outcome.error is not None:
                results.append(
                    self._apply_site_check_error(link, outcome.error, source=source)
                )
                continue
            http_status, check_status = outcome.value or (None, SiteCheckStatus.ERROR)
            results.append(
                self._apply_site_check_success(
                    link,
                    http_status=http_status,
                    check_status=check_status,
                    source=source,
                )
            )
        return results

    def _apply_site_check_success(
        self,
        link: AssetItemLinkModel,
        *,
        http_status: int | None,
        check_status: SiteCheckStatus,
        source: str = "manual",
    ) -> SiteCheckResult:
        link_asset_id = link.asset_item_id
        link.site_check_status = check_status
        link.site_checked_at = datetime.now(timezone.utc)
        link.site_check_http_status = http_status
        if check_status in {SiteCheckStatus.OK, SiteCheckStatus.REDIRECT}:
            mark_retry_success(
                link,
                attempted_at_column=self.RETRYABLE_KIND.attempted_at_column,
                retry_count_column=self.RETRYABLE_KIND.retry_count_column,
            )
        else:
            mark_retry_failure(
                link,
                attempted_at_column=self.RETRYABLE_KIND.attempted_at_column,
                retry_count_column=self.RETRYABLE_KIND.retry_count_column,
            )
        record_asset_job_outcome(
            self.session,
            asset_item_id=link_asset_id,
            kind="link_site_check",
            status=(
                "succeeded"
                if check_status in {SiteCheckStatus.OK, SiteCheckStatus.REDIRECT}
                else "failed"
            ),
            source=source,
            detail={"http_status": http_status},
            started_at=link.site_checked_at,
            finished_at=link.site_checked_at,
        )
        return commit_and_return(
            self.session,
            SiteCheckResult(link_asset_id, check_status.value, http_status),
        )

    def _apply_site_check_error(
        self,
        link: AssetItemLinkModel,
        exc: Exception,
        *,
        source: str = "manual",
    ) -> SiteCheckResult:
        link_asset_id = link.asset_item_id
        return rollback_mark_failure_and_return(
            self.session,
            exc,
            logger=logger,
            log_message="Site check failed for asset %d: %s",
            log_args=(link_asset_id, exc),
            mark_failure=lambda err: self._mark_site_check_error(
                link,
                message=self._sanitize_site_check_exception(err),
                checked_at=True,
                source=source,
            ),
            result_factory=lambda error: SiteCheckResult(
                link_asset_id,
                "error",
                message=self._sanitize_site_check_exception(error),
            ),
        )

    def _query_by_asset_ids(self, asset_ids: list[int]) -> list[AssetItemLinkModel]:
        return (
            self.session.query(AssetItemLinkModel)
            .join(AssetItemModel, AssetItemModel.id == AssetItemLinkModel.asset_item_id)
            .filter(AssetItemModel.deleted_at.is_(None))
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
            .join(AssetItemModel, AssetItemModel.id == AssetItemLinkModel.asset_item_id)
            .filter(AssetItemModel.deleted_at.is_(None))
        )
        query = apply_retryable_mode_filters(
            query,
            mode=mode,
            status_column=self.RETRYABLE_KIND.status_column,
            new_status=SiteCheckStatus.UNKNOWN,
            failed_statuses=set(self.RETRYABLE_KIND.failed_statuses),
            attempted_at_column=self.RETRYABLE_KIND.attempted_at_column,
            retry_count_column=self.RETRYABLE_KIND.retry_count_column,
            disabled_at_column=self.RETRYABLE_KIND.disabled_at_column,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
            force=force,
            stale_at_column=AssetItemLinkModel.site_checked_at,
            stale_after_hours=fast_domain_config.assets.site_check_stale_after_hours,
        )

        query = query.order_by(
            self.RETRYABLE_KIND.attempted_at_column.asc().nulls_first(),
            AssetItemLinkModel.asset_item_id.asc(),
        )

        if limit is not None:
            query = query.limit(limit)

        return query.all()

    def _mark_site_check_started(self, link: AssetItemLinkModel) -> None:
        self.RETRYABLE_KIND.write_value(
            link,
            self.RETRYABLE_KIND.attempted_at_column,
            datetime.now(timezone.utc),
        )
        self.session.commit()
