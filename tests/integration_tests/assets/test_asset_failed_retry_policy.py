from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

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
from fast_domain.assets.services.asset_verification_service import (
    AssetVerificationService,
)
from fast_domain.assets.services.link_screenshot_sync_service import (
    LinkScreenshotSyncService,
)
from fast_domain.assets.services.link_site_check_service import LinkSiteCheckService
from fast_domain.assets.services.youtube_download_service import YoutubeDownloadService
from fast_domain.assets.services.youtube_thumbnail_sync_service import (
    YoutubeThumbnailSyncService,
)
from tests.fixtures.assets import persist_link_asset, persist_youtube_asset


def _asset(asset_id: int | None, asset_type: AssetType) -> AssetItemModel:
    suffix = uuid4().hex
    asset = AssetItemModel(
        title=f"Asset {suffix}",
        type=asset_type,
        identity_type="test_asset_id",
        identity_key=f"test:{suffix}",
        storage_path="uploads/test.bin",
        size_bytes=1,
        note="",
        meta={},
        verification_status=AssetVerificationStatus.NOT_REQUIRED,
        source="test",
    )
    if asset_id is not None:
        asset.id = asset_id
    return asset


def _make_verification_failed_asset(
    db_test,
    *,
    attempted_at,
    retry_count: int,
    disabled_at=None,
) -> AssetItemModel:
    asset = _asset(None, AssetType.AUDIO)
    asset.verification_status = AssetVerificationStatus.VERIFICATION_FAILED
    asset.verification_attempted_at = attempted_at
    asset.verification_retry_count = retry_count
    asset.verification_disabled_at = disabled_at
    db_test.add(asset)
    db_test.flush()
    return asset


async def _make_retry_link(
    db_test,
    *,
    site_status=SiteCheckStatus.UNKNOWN,
    site_attempted_at=None,
    site_retry_count=0,
    site_disabled_at=None,
    screenshot_status=ScreenshotSyncStatus.NONE,
    screenshot_attempted_at=None,
    screenshot_retry_count=0,
    screenshot_disabled_at=None,
) -> AssetItemLinkModel:
    return await persist_link_asset(
        db_test,
        link_fields={
            "site_check_status": site_status,
            "site_check_attempted_at": site_attempted_at,
            "site_check_retry_count": site_retry_count,
            "site_check_disabled_at": site_disabled_at,
            "screenshot_sync_status": screenshot_status,
            "screenshot_attempted_at": screenshot_attempted_at,
            "screenshot_retry_count": screenshot_retry_count,
            "screenshot_disabled_at": screenshot_disabled_at,
        },
    )


async def _make_retry_youtube(
    db_test,
    *,
    status=ThumbnailSyncStatus.NONE,
    attempted_at=None,
    retry_count=0,
    disabled_at=None,
) -> AssetItemYoutubeModel:
    return await persist_youtube_asset(
        db_test,
        youtube_fields={
            "thumbnail_url": "https://img.youtube.com/vi/test/hqdefault.jpg",
            "thumbnail_sync_status": status,
            "thumbnail_attempted_at": attempted_at,
            "thumbnail_retry_count": retry_count,
            "thumbnail_disabled_at": disabled_at,
        },
    )


async def _make_retry_youtube_download(
    db_test,
    *,
    status=YoutubeDownloadStatus.NONE,
    attempted_at=None,
    retry_count=0,
    disabled_at=None,
    requested=True,
) -> AssetItemYoutubeModel:
    return await persist_youtube_asset(
        db_test,
        download_requested=requested,
        download_status=status,
        youtube_fields={
            "download_attempted_at": attempted_at,
            "download_retry_count": retry_count,
            "download_disabled_at": disabled_at,
        },
    )


@pytest.mark.parametrize(
    "family",
    [
        pytest.param("verification", id="asset-verification"),
        pytest.param("link-site", id="link-site-check"),
        pytest.param("link-screenshot", id="link-screenshot"),
        pytest.param("youtube-thumbnail", id="youtube-thumbnail"),
        pytest.param("youtube-download", id="youtube-download"),
    ],
)
async def test_failed_candidates_respect_retry_policy(db_test, monkeypatch, family):
    from types import SimpleNamespace

    old = datetime.now(timezone.utc) - timedelta(days=8)
    recent = datetime.now(timezone.utc) - timedelta(days=1)
    not_requested_id = None

    if family == "verification":
        eligible = _make_verification_failed_asset(
            db_test, attempted_at=old, retry_count=1
        )
        recent_item = _make_verification_failed_asset(
            db_test, attempted_at=recent, retry_count=1
        )
        maxed = _make_verification_failed_asset(
            db_test, attempted_at=old, retry_count=5
        )
        disabled = _make_verification_failed_asset(
            db_test, attempted_at=old, retry_count=1, disabled_at=old
        )
        service = AssetVerificationService(session=db_test)
        candidate_ids = lambda force: service.list_candidate_ids(
            mode="failed", retry_after_days=7, max_retries=5, force=force
        )
        eligible_id = eligible.id
        excluded_ids = {recent_item.id, maxed.id, disabled.id}
        maxed_disabled_at = lambda: maxed.verification_disabled_at
    elif family == "link-site":
        eligible = await _make_retry_link(
            db_test,
            site_status=SiteCheckStatus.ERROR,
            site_attempted_at=old,
            site_retry_count=1,
        )
        recent_item = await _make_retry_link(
            db_test,
            site_status=SiteCheckStatus.TIMEOUT,
            site_attempted_at=recent,
            site_retry_count=1,
        )
        maxed = await _make_retry_link(
            db_test,
            site_status=SiteCheckStatus.ERROR,
            site_attempted_at=old,
            site_retry_count=5,
        )
        disabled = await _make_retry_link(
            db_test,
            site_status=SiteCheckStatus.ERROR,
            site_attempted_at=old,
            site_retry_count=1,
            site_disabled_at=old,
        )
        service = LinkSiteCheckService(session=db_test)
        monkeypatch.setattr(
            "fast_domain.config.config.assets.site_check_parallelism", 1
        )
        monkeypatch.setattr(
            service,
            "_check_link_model",
            lambda link, **_kwargs: SimpleNamespace(asset_id=link.asset_item_id),
        )
        candidate_ids = lambda force: [
            result.asset_id
            for result in service.check_sites(
                mode="failed", retry_after_days=7, max_retries=5, force=force
            )
        ]
        eligible_id = eligible.asset_item_id
        excluded_ids = {
            recent_item.asset_item_id,
            maxed.asset_item_id,
            disabled.asset_item_id,
        }
        maxed_disabled_at = lambda: maxed.site_check_disabled_at
    elif family == "link-screenshot":
        eligible = await _make_retry_link(
            db_test,
            screenshot_status=ScreenshotSyncStatus.FAILED,
            screenshot_attempted_at=old,
            screenshot_retry_count=1,
        )
        recent_item = await _make_retry_link(
            db_test,
            screenshot_status=ScreenshotSyncStatus.FAILED,
            screenshot_attempted_at=recent,
            screenshot_retry_count=1,
        )
        maxed = await _make_retry_link(
            db_test,
            screenshot_status=ScreenshotSyncStatus.FAILED,
            screenshot_attempted_at=old,
            screenshot_retry_count=5,
        )
        disabled = await _make_retry_link(
            db_test,
            screenshot_status=ScreenshotSyncStatus.FAILED,
            screenshot_attempted_at=old,
            screenshot_retry_count=1,
            screenshot_disabled_at=old,
        )
        service = LinkScreenshotSyncService(session=db_test)
        monkeypatch.setattr(
            "fast_domain.config.config.assets.screenshot_parallelism", 1
        )
        monkeypatch.setattr(
            service,
            "_sync_screenshot_model",
            lambda link, **_kwargs: SimpleNamespace(asset_id=link.asset_item_id),
        )
        candidate_ids = lambda force: [
            result.asset_id
            for result in service.sync_screenshots(
                mode="failed", retry_after_days=7, max_retries=5, force=force
            )
        ]
        eligible_id = eligible.asset_item_id
        excluded_ids = {
            recent_item.asset_item_id,
            maxed.asset_item_id,
            disabled.asset_item_id,
        }
        maxed_disabled_at = lambda: maxed.screenshot_disabled_at
    elif family == "youtube-thumbnail":
        eligible = await _make_retry_youtube(
            db_test,
            status=ThumbnailSyncStatus.FAILED,
            attempted_at=old,
            retry_count=1,
        )
        recent_item = await _make_retry_youtube(
            db_test,
            status=ThumbnailSyncStatus.FAILED,
            attempted_at=recent,
            retry_count=1,
        )
        maxed = await _make_retry_youtube(
            db_test,
            status=ThumbnailSyncStatus.FAILED,
            attempted_at=old,
            retry_count=5,
        )
        disabled = await _make_retry_youtube(
            db_test,
            status=ThumbnailSyncStatus.FAILED,
            attempted_at=old,
            retry_count=1,
            disabled_at=old,
        )
        service = YoutubeThumbnailSyncService(session=db_test)
        monkeypatch.setattr(
            "fast_domain.config.config.assets.thumbnail_sync_parallelism", 1
        )
        monkeypatch.setattr(
            service,
            "_sync_thumbnail_model",
            lambda youtube, **_kwargs: SimpleNamespace(
                asset_id=youtube.asset_item_id
            ),
        )
        candidate_ids = lambda force: [
            result.asset_id
            for result in service.sync_thumbnails(
                mode="failed", retry_after_days=7, max_retries=5, force=force
            )
        ]
        eligible_id = eligible.asset_item_id
        excluded_ids = {
            recent_item.asset_item_id,
            maxed.asset_item_id,
            disabled.asset_item_id,
        }
        maxed_disabled_at = lambda: maxed.thumbnail_disabled_at
    else:
        eligible = await _make_retry_youtube_download(
            db_test,
            status=YoutubeDownloadStatus.FAILED,
            attempted_at=old,
            retry_count=1,
        )
        recent_item = await _make_retry_youtube_download(
            db_test,
            status=YoutubeDownloadStatus.FAILED,
            attempted_at=recent,
            retry_count=1,
        )
        maxed = await _make_retry_youtube_download(
            db_test,
            status=YoutubeDownloadStatus.FAILED,
            attempted_at=old,
            retry_count=5,
        )
        disabled = await _make_retry_youtube_download(
            db_test,
            status=YoutubeDownloadStatus.FAILED,
            attempted_at=old,
            retry_count=1,
            disabled_at=old,
        )
        not_requested = await _make_retry_youtube_download(
            db_test,
            status=YoutubeDownloadStatus.FAILED,
            attempted_at=old,
            retry_count=1,
            requested=False,
        )
        service = YoutubeDownloadService(session=db_test)
        monkeypatch.setattr(
            service,
            "_download_model",
            lambda asset_id, **_kwargs: SimpleNamespace(asset_id=asset_id),
        )
        candidate_ids = lambda force: [
            result.asset_id
            for result in service.download_assets(
                mode="failed", retry_after_days=7, max_retries=5, force=force
            )
        ]
        eligible_id = eligible.asset_item_id
        excluded_ids = {
            recent_item.asset_item_id,
            maxed.asset_item_id,
            disabled.asset_item_id,
        }
        not_requested_id = not_requested.asset_item_id
        maxed_disabled_at = lambda: maxed.download_disabled_at

    ids = candidate_ids(False)
    forced_ids = candidate_ids(True)

    assert ids == [eligible_id]
    assert {eligible_id, *excluded_ids}.issubset(set(forced_ids))
    if not_requested_id is not None:
        assert not_requested_id not in forced_ids
    assert maxed_disabled_at() is None


async def test_stale_candidates_respect_service_specific_timestamps(db_test, monkeypatch):
    old = datetime.now(timezone.utc) - timedelta(hours=48)
    recent = datetime.now(timezone.utc) - timedelta(hours=1)
    monkeypatch.setattr("fast_domain.config.config.assets.site_check_stale_after_hours", 24)
    monkeypatch.setattr("fast_domain.config.config.assets.screenshot_stale_after_hours", 24)
    monkeypatch.setattr("fast_domain.config.config.assets.thumbnail_stale_after_hours", 24)

    stale_site = await _make_retry_link(
        db_test,
        site_status=SiteCheckStatus.OK,
        site_attempted_at=old,
    )
    stale_site.site_checked_at = old
    recent_site = await _make_retry_link(
        db_test,
        site_status=SiteCheckStatus.OK,
        site_attempted_at=recent,
    )
    recent_site.site_checked_at = recent

    stale_screenshot = await _make_retry_link(
        db_test,
        screenshot_status=ScreenshotSyncStatus.SYNCED,
    )
    stale_screenshot.screenshot_synced_at = old
    recent_screenshot = await _make_retry_link(
        db_test,
        screenshot_status=ScreenshotSyncStatus.SYNCED,
    )
    recent_screenshot.screenshot_synced_at = recent
    failed_screenshot = await _make_retry_link(
        db_test,
        screenshot_status=ScreenshotSyncStatus.FAILED,
    )
    failed_screenshot.screenshot_synced_at = old

    stale_thumbnail = await _make_retry_youtube(
        db_test,
        status=ThumbnailSyncStatus.SYNCED,
    )
    stale_thumbnail.thumbnail_synced_at = old
    recent_thumbnail = await _make_retry_youtube(
        db_test,
        status=ThumbnailSyncStatus.SYNCED,
    )
    recent_thumbnail.thumbnail_synced_at = recent
    failed_thumbnail = await _make_retry_youtube(
        db_test,
        status=ThumbnailSyncStatus.FAILED,
    )
    failed_thumbnail.thumbnail_synced_at = old
    db_test.commit()

    site_ids = [
        item.asset_item_id
        for item in LinkSiteCheckService(session=db_test)._query_check_candidates(
            mode="stale",
        )
    ]
    screenshot_ids = [
        item.asset_item_id
        for item in LinkScreenshotSyncService(session=db_test)._query_sync_candidates(
            mode="stale",
        )
    ]
    thumbnail_ids = YoutubeThumbnailSyncService(session=db_test)._query_sync_candidates(
        mode="stale",
    )

    assert stale_site.asset_item_id in site_ids
    assert recent_site.asset_item_id not in site_ids
    assert stale_screenshot.asset_item_id in screenshot_ids
    assert recent_screenshot.asset_item_id not in screenshot_ids
    assert failed_screenshot.asset_item_id not in screenshot_ids
    assert stale_thumbnail.asset_item_id in thumbnail_ids
    assert recent_thumbnail.asset_item_id not in thumbnail_ids
    assert failed_thumbnail.asset_item_id not in thumbnail_ids


async def test_interrupted_site_check_persists_attempt_and_prioritizes_unattempted(
    db_test,
    monkeypatch,
):
    first = await _make_retry_link(db_test, site_status=SiteCheckStatus.UNKNOWN)
    second = await _make_retry_link(db_test, site_status=SiteCheckStatus.UNKNOWN)
    db_test.commit()
    service = LinkSiteCheckService(db_test)

    class WorkerStopped(BaseException):
        pass

    def stop_during_fetch(url):
        raise WorkerStopped

    monkeypatch.setattr(service, "_fetch_status", stop_during_fetch)

    with pytest.raises(WorkerStopped):
        service.check_sites(mode="new", limit=1)

    assert first.site_check_attempted_at is not None
    next_candidates = service._query_check_candidates(mode="new", limit=1)
    assert next_candidates[0].asset_item_id == second.asset_item_id
