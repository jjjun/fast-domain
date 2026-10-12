"""Registry of asset maintenance jobs that support failed retries."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable

from sqlalchemy.orm.attributes import InstrumentedAttribute

from fast_domain.assets.models.asset_item import (
    AssetItemModel,
    AssetType,
    AssetVerificationStatus,
)
from fast_domain.assets.models.asset_item_link import (
    AssetItemLinkModel,
    ScreenshotSyncStatus,
    SiteCheckStatus,
)
from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    ThumbnailSyncStatus,
    YoutubeDownloadStatus,
)
from fast_domain.assets.services.retry_policy import (
    FailedRetryPolicy,
    build_failed_retry_policy,
)

PERMANENT_DISABLED_REASON = "permanent"
"""Reserved disabled_reason written only by the YouTube permanent-failure path."""


class RetryableKind(str, Enum):
    """Job-log kind names for asset maintenance tasks with retry bookkeeping."""

    VERIFICATION = "verification"
    LINK_SITE_CHECK = "link_site_check"
    LINK_SCREENSHOT_SYNC = "link_screenshot_sync"
    YOUTUBE_THUMBNAIL_SYNC = "youtube_thumbnail_sync"
    YOUTUBE_DOWNLOAD = "youtube_download"


@dataclass(frozen=True)
class RetryableKindConfig:
    """Model columns and retry policy for one asset maintenance job."""

    kind: RetryableKind
    model: type
    asset_types: frozenset[AssetType]
    status_column: InstrumentedAttribute[Any]
    failed_statuses: tuple[Enum, ...]
    attempted_at_column: InstrumentedAttribute[Any]
    retry_count_column: InstrumentedAttribute[Any]
    disabled_at_column: InstrumentedAttribute[Any]
    disabled_reason_column: InstrumentedAttribute[Any]
    policy_factory: Callable[..., FailedRetryPolicy]

    def read_value(self, target: object, column: InstrumentedAttribute[Any]) -> Any:
        return getattr(target, column.key)

    def write_value(
        self,
        target: object,
        column: InstrumentedAttribute[Any],
        value: Any,
    ) -> None:
        setattr(target, column.key, value)


RETRYABLE_KINDS: dict[RetryableKind, RetryableKindConfig] = {
    RetryableKind.VERIFICATION: RetryableKindConfig(
        kind=RetryableKind.VERIFICATION,
        model=AssetItemModel,
        asset_types=frozenset({AssetType.AUDIO, AssetType.VIDEO}),
        status_column=AssetItemModel.verification_status,
        failed_statuses=(AssetVerificationStatus.VERIFICATION_FAILED,),
        attempted_at_column=AssetItemModel.verification_attempted_at,
        retry_count_column=AssetItemModel.verification_retry_count,
        disabled_at_column=AssetItemModel.verification_disabled_at,
        disabled_reason_column=AssetItemModel.verification_disabled_reason,
        policy_factory=build_failed_retry_policy,
    ),
    RetryableKind.LINK_SITE_CHECK: RetryableKindConfig(
        kind=RetryableKind.LINK_SITE_CHECK,
        model=AssetItemLinkModel,
        asset_types=frozenset({AssetType.LINK}),
        status_column=AssetItemLinkModel.site_check_status,
        failed_statuses=(SiteCheckStatus.ERROR, SiteCheckStatus.TIMEOUT),
        attempted_at_column=AssetItemLinkModel.site_check_attempted_at,
        retry_count_column=AssetItemLinkModel.site_check_retry_count,
        disabled_at_column=AssetItemLinkModel.site_check_disabled_at,
        disabled_reason_column=AssetItemLinkModel.site_check_disabled_reason,
        policy_factory=build_failed_retry_policy,
    ),
    RetryableKind.LINK_SCREENSHOT_SYNC: RetryableKindConfig(
        kind=RetryableKind.LINK_SCREENSHOT_SYNC,
        model=AssetItemLinkModel,
        asset_types=frozenset({AssetType.LINK}),
        status_column=AssetItemLinkModel.screenshot_sync_status,
        failed_statuses=(ScreenshotSyncStatus.FAILED,),
        attempted_at_column=AssetItemLinkModel.screenshot_attempted_at,
        retry_count_column=AssetItemLinkModel.screenshot_retry_count,
        disabled_at_column=AssetItemLinkModel.screenshot_disabled_at,
        disabled_reason_column=AssetItemLinkModel.screenshot_disabled_reason,
        policy_factory=build_failed_retry_policy,
    ),
    RetryableKind.YOUTUBE_THUMBNAIL_SYNC: RetryableKindConfig(
        kind=RetryableKind.YOUTUBE_THUMBNAIL_SYNC,
        model=AssetItemYoutubeModel,
        asset_types=frozenset({AssetType.YOUTUBE}),
        status_column=AssetItemYoutubeModel.thumbnail_sync_status,
        failed_statuses=(ThumbnailSyncStatus.FAILED,),
        attempted_at_column=AssetItemYoutubeModel.thumbnail_attempted_at,
        retry_count_column=AssetItemYoutubeModel.thumbnail_retry_count,
        disabled_at_column=AssetItemYoutubeModel.thumbnail_disabled_at,
        disabled_reason_column=AssetItemYoutubeModel.thumbnail_disabled_reason,
        policy_factory=build_failed_retry_policy,
    ),
    RetryableKind.YOUTUBE_DOWNLOAD: RetryableKindConfig(
        kind=RetryableKind.YOUTUBE_DOWNLOAD,
        model=AssetItemYoutubeModel,
        asset_types=frozenset({AssetType.YOUTUBE}),
        status_column=AssetItemYoutubeModel.download_status,
        failed_statuses=(YoutubeDownloadStatus.FAILED,),
        attempted_at_column=AssetItemYoutubeModel.download_attempted_at,
        retry_count_column=AssetItemYoutubeModel.download_retry_count,
        disabled_at_column=AssetItemYoutubeModel.download_disabled_at,
        disabled_reason_column=AssetItemYoutubeModel.download_disabled_reason,
        policy_factory=build_failed_retry_policy,
    ),
}


def resolve_retryable_kind(value: RetryableKind | str) -> RetryableKind:
    """Return a registered kind or raise a useful error for unknown names."""
    if isinstance(value, RetryableKind):
        return value
    try:
        return RetryableKind(value)
    except ValueError:
        choices = ", ".join(kind.value for kind in RetryableKind)
        raise ValueError(f"kind must be one of: {choices}") from None
