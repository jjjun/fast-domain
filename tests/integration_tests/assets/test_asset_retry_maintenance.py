from datetime import datetime, timezone

import pytest

from fast_domain.assets.models.asset_item import (
    AssetType,
    AssetVerificationStatus,
)
from fast_domain.assets.services.asset_verification_service import (
    AssetVerificationService,
)
from fast_domain.assets.services.link_screenshot_sync_service import (
    LinkScreenshotSyncService,
)
from fast_domain.assets.services.link_site_check_service import LinkSiteCheckService
from fast_domain.assets.services.retry_maintenance_service import (
    AssetRetryMaintenanceService,
    RetryBacklogCounts,
)
from fast_domain.assets.services.retry_policy import apply_failed_retry_filters
from fast_domain.assets.services.retryable_kinds import (
    RETRYABLE_KINDS,
    RetryableKind,
)
from fast_domain.assets.services.youtube_download_service import (
    YoutubeDownloadService,
)
from fast_domain.assets.services.youtube_thumbnail_sync_service import (
    YoutubeThumbnailSyncService,
)
from fast_domain.config import config as fast_domain_config
from tests.fixtures.assets import (
    make_test_asset_item,
    persist_link_asset,
    persist_youtube_asset,
)

SERVICE_BY_KIND = {
    RetryableKind.VERIFICATION: AssetVerificationService,
    RetryableKind.LINK_SITE_CHECK: LinkSiteCheckService,
    RetryableKind.LINK_SCREENSHOT_SYNC: LinkScreenshotSyncService,
    RetryableKind.YOUTUBE_THUMBNAIL_SYNC: YoutubeThumbnailSyncService,
    RetryableKind.YOUTUBE_DOWNLOAD: YoutubeDownloadService,
}


async def _make_retry_row(
    session,
    kind: RetryableKind,
    *,
    retry_count: int,
    disabled_at=None,
    disabled_reason: str = "",
    failed: bool = True,
):
    kind_config = RETRYABLE_KINDS[kind]
    status = kind_config.failed_statuses[0] if failed else None
    values = {
        kind_config.retry_count_column.key: retry_count,
        kind_config.disabled_at_column.key: disabled_at,
        kind_config.disabled_reason_column.key: disabled_reason,
    }
    if status is not None:
        values[kind_config.status_column.key] = status

    if kind is RetryableKind.VERIFICATION:
        asset = make_test_asset_item(
            title="Retry maintenance verification",
            type=AssetType.AUDIO,
            storage_path="assets/retry-test.mp3",
            size_bytes=1,
            note="",
            meta={},
            **values,
        )
        if not failed:
            asset.verification_status = AssetVerificationStatus.NOT_REQUIRED
        session.add(asset)
        session.flush()
        return asset

    if kind in {
        RetryableKind.LINK_SITE_CHECK,
        RetryableKind.LINK_SCREENSHOT_SYNC,
    }:
        return await persist_link_asset(session, link_fields=values)

    return await persist_youtube_asset(
        session,
        download_requested=True,
        youtube_fields=values,
    )


def _row_id(row, kind: RetryableKind) -> int:
    return row.id


@pytest.mark.parametrize("kind", list(RetryableKind))
def test_retry_services_use_registered_columns(kind):
    service = SERVICE_BY_KIND[kind]

    assert service.RETRYABLE_KIND is RETRYABLE_KINDS[kind]


@pytest.mark.parametrize("kind", list(RetryableKind))
async def test_retry_backlog_counts_each_state_for_every_kind(
    db_test,
    monkeypatch,
    kind,
):
    monkeypatch.setattr(fast_domain_config.assets, "failed_max_retries", 2)
    await _make_retry_row(db_test, kind, retry_count=1)
    await _make_retry_row(db_test, kind, retry_count=2)
    await _make_retry_row(
        db_test,
        kind,
        retry_count=2,
        disabled_at=datetime.now(timezone.utc),
        disabled_reason="retry_exhausted",
    )

    backlog = AssetRetryMaintenanceService(db_test).get_backlog([kind])

    assert backlog[kind] == RetryBacklogCounts(retrying=1, exhausted=1, abandoned=1)


@pytest.mark.parametrize("kind", list(RetryableKind))
async def test_zero_max_retries_makes_failed_rows_exhausted_immediately(
    db_test,
    monkeypatch,
    kind,
):
    monkeypatch.setattr(fast_domain_config.assets, "failed_max_retries", 0)
    await _make_retry_row(db_test, kind, retry_count=0)

    backlog = AssetRetryMaintenanceService(db_test).get_backlog([kind])

    assert backlog[kind] == RetryBacklogCounts(retrying=0, exhausted=1, abandoned=0)


@pytest.mark.parametrize("kind", list(RetryableKind))
async def test_abandon_exhausted_dry_run_and_execute_only_update_exhausted_rows(
    db_test,
    monkeypatch,
    kind,
):
    monkeypatch.setattr(fast_domain_config.assets, "failed_max_retries", 2)
    retrying = await _make_retry_row(db_test, kind, retry_count=1)
    exhausted = await _make_retry_row(db_test, kind, retry_count=2)
    nonfailed = await _make_retry_row(
        db_test,
        kind,
        retry_count=2,
        failed=False,
    )
    already_permanent = await _make_retry_row(
        db_test,
        RetryableKind.YOUTUBE_DOWNLOAD,
        retry_count=2,
        disabled_at=datetime.now(timezone.utc),
        disabled_reason="permanent",
    )
    service = AssetRetryMaintenanceService(db_test)

    dry_run = service.abandon_exhausted([kind])

    assert dry_run[kind].matched == 1
    assert dry_run[kind].changed == 0
    assert RETRYABLE_KINDS[kind].read_value(
        exhausted,
        RETRYABLE_KINDS[kind].disabled_at_column,
    ) is None

    with pytest.raises(ValueError, match="reserved"):
        service.abandon_exhausted([kind], reason="permanent", execute=True)

    executed = service.abandon_exhausted([kind], execute=True)
    kind_config = RETRYABLE_KINDS[kind]
    db_test.expire_all()
    exhausted = db_test.get(kind_config.model, _row_id(exhausted, kind))
    retrying = db_test.get(kind_config.model, _row_id(retrying, kind))
    nonfailed = db_test.get(kind_config.model, _row_id(nonfailed, kind))

    assert executed[kind].matched == 1
    assert executed[kind].changed == 1
    assert kind_config.read_value(exhausted, kind_config.disabled_reason_column) == "retry_exhausted"
    disabled_at = kind_config.read_value(exhausted, kind_config.disabled_at_column)
    assert disabled_at is not None
    assert disabled_at.tzinfo is not None
    assert disabled_at.utcoffset().total_seconds() == 0
    assert kind_config.read_value(retrying, kind_config.disabled_at_column) is None
    assert kind_config.read_value(nonfailed, kind_config.disabled_at_column) is None
    assert already_permanent.download_disabled_reason == "permanent"


async def test_reinstate_clears_retry_state_skips_permanent_and_restores_failed_selection(
    db_test,
    monkeypatch,
):
    kind = RetryableKind.YOUTUBE_DOWNLOAD
    kind_config = RETRYABLE_KINDS[kind]
    monkeypatch.setattr(fast_domain_config.assets, "failed_max_retries", 2)
    abandoned = await _make_retry_row(
        db_test,
        kind,
        retry_count=2,
        disabled_at=datetime.now(timezone.utc),
        disabled_reason="retry_exhausted",
    )
    permanent = await _make_retry_row(
        db_test,
        kind,
        retry_count=3,
        disabled_at=datetime.now(timezone.utc),
        disabled_reason="permanent",
    )
    service = AssetRetryMaintenanceService(db_test)

    dry_run = service.reinstate_abandoned([kind])

    assert dry_run[kind].matched == 1
    assert dry_run[kind].changed == 0
    assert abandoned.download_disabled_at is not None
    assert permanent.download_disabled_at is not None

    reinstated = service.reinstate_abandoned([kind], execute=True)
    db_test.expire_all()
    abandoned = db_test.get(kind_config.model, _row_id(abandoned, kind))
    permanent = db_test.get(kind_config.model, _row_id(permanent, kind))

    assert reinstated[kind].matched == 1
    assert reinstated[kind].changed == 1
    assert kind_config.read_value(abandoned, kind_config.disabled_at_column) is None
    assert kind_config.read_value(abandoned, kind_config.disabled_reason_column) == ""
    assert kind_config.read_value(abandoned, kind_config.retry_count_column) == 0
    assert permanent.download_disabled_reason == "permanent"

    policy = kind_config.policy_factory(retry_after_days=0, max_retries=2)
    query = db_test.query(kind_config.model.id).filter(
        kind_config.status_column.in_(kind_config.failed_statuses),
        kind_config.model.asset_item_id == abandoned.asset_item_id,
    )
    selected = apply_failed_retry_filters(
        query,
        attempted_at_column=kind_config.attempted_at_column,
        retry_count_column=kind_config.retry_count_column,
        disabled_at_column=kind_config.disabled_at_column,
        policy=policy,
    )

    assert selected.first() is not None

    reinstated_permanent = service.reinstate_abandoned(
        [kind],
        include_permanent=True,
        execute=True,
    )
    db_test.expire_all()
    permanent = db_test.get(kind_config.model, _row_id(permanent, kind))

    assert reinstated_permanent[kind].matched == 1
    assert reinstated_permanent[kind].changed == 1
    assert permanent.download_disabled_at is None
    assert permanent.download_disabled_reason == ""
    assert permanent.download_retry_count == 0
