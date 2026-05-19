from datetime import datetime, timedelta, timezone
from uuid import uuid4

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


def _make_link(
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
    asset = _asset(None, AssetType.LINK)
    db_test.add(asset)
    db_test.flush()
    link = AssetItemLinkModel(
        asset_item_id=asset.id,
        url=f"https://example.com/{uuid4().hex}",
        link_type="other",
        site_name="",
        description="",
        site_check_status=site_status,
        site_check_attempted_at=site_attempted_at,
        site_check_retry_count=site_retry_count,
        site_check_disabled_at=site_disabled_at,
        screenshot_sync_status=screenshot_status,
        screenshot_attempted_at=screenshot_attempted_at,
        screenshot_retry_count=screenshot_retry_count,
        screenshot_disabled_at=screenshot_disabled_at,
    )
    db_test.add(link)
    db_test.flush()
    return link


def _make_youtube(
    db_test,
    *,
    status=ThumbnailSyncStatus.NONE,
    attempted_at=None,
    retry_count=0,
    disabled_at=None,
) -> AssetItemYoutubeModel:
    asset = _asset(None, AssetType.YOUTUBE)
    db_test.add(asset)
    db_test.flush()
    video_id = uuid4().hex[:11]
    youtube = AssetItemYoutubeModel(
        asset_item_id=asset.id,
        video_id=video_id,
        youtube_url=f"https://www.youtube.com/watch?v={video_id}",
        channel_name="Test",
        duration_ms=1000,
        thumbnail_url=f"https://img.youtube.com/vi/{video_id}/maxresdefault.jpg",
        thumbnail_sync_status=status,
        thumbnail_attempted_at=attempted_at,
        thumbnail_retry_count=retry_count,
        thumbnail_disabled_at=disabled_at,
    )
    db_test.add(youtube)
    db_test.flush()
    return youtube


def _make_youtube_download(
    db_test,
    *,
    status=YoutubeDownloadStatus.NONE,
    attempted_at=None,
    retry_count=0,
    disabled_at=None,
    requested=True,
) -> AssetItemYoutubeModel:
    asset = _asset(None, AssetType.YOUTUBE)
    db_test.add(asset)
    db_test.flush()
    video_id = uuid4().hex[:11]
    youtube = AssetItemYoutubeModel(
        asset_item_id=asset.id,
        video_id=video_id,
        youtube_url=f"https://www.youtube.com/watch?v={video_id}",
        channel_name="Test",
        duration_ms=1000,
        thumbnail_url=f"https://img.youtube.com/vi/{video_id}/maxresdefault.jpg",
        download_requested=requested,
        download_status=status,
        download_attempted_at=attempted_at,
        download_retry_count=retry_count,
        download_disabled_at=disabled_at,
    )
    db_test.add(youtube)
    db_test.flush()
    return youtube


def test_verification_failed_candidates_respect_retry_policy(db_test):
    old = datetime.now(timezone.utc) - timedelta(days=8)
    recent = datetime.now(timezone.utc) - timedelta(days=1)
    eligible = _make_verification_failed_asset(
        db_test,
        attempted_at=old,
        retry_count=1,
    )
    recent_item = _make_verification_failed_asset(
        db_test,
        attempted_at=recent,
        retry_count=1,
    )
    maxed = _make_verification_failed_asset(
        db_test,
        attempted_at=old,
        retry_count=5,
    )
    disabled = _make_verification_failed_asset(
        db_test,
        attempted_at=old,
        retry_count=1,
        disabled_at=old,
    )

    service = AssetVerificationService(session=db_test)

    ids = service.list_candidate_ids(
        mode="failed",
        retry_after_days=7,
        max_retries=5,
    )
    forced_ids = service.list_candidate_ids(
        mode="failed",
        retry_after_days=7,
        max_retries=5,
        force=True,
    )

    assert ids == [eligible.id]
    assert {eligible.id, recent_item.id, maxed.id, disabled.id}.issubset(set(forced_ids))
    assert maxed.verification_disabled_at is None


def test_link_site_failed_candidates_respect_retry_policy(db_test):
    old = datetime.now(timezone.utc) - timedelta(days=8)
    recent = datetime.now(timezone.utc) - timedelta(days=1)
    eligible = _make_link(
        db_test,
        site_status=SiteCheckStatus.ERROR,
        site_attempted_at=old,
        site_retry_count=1,
    )
    recent_item = _make_link(
        db_test,
        site_status=SiteCheckStatus.TIMEOUT,
        site_attempted_at=recent,
        site_retry_count=1,
    )
    maxed = _make_link(
        db_test,
        site_status=SiteCheckStatus.ERROR,
        site_attempted_at=old,
        site_retry_count=5,
    )
    disabled = _make_link(
        db_test,
        site_status=SiteCheckStatus.ERROR,
        site_attempted_at=old,
        site_retry_count=1,
        site_disabled_at=old,
    )

    service = LinkSiteCheckService(session=db_test)

    ids = [
        item.asset_item_id
        for item in service._query_check_candidates(
            mode="failed",
            retry_after_days=7,
            max_retries=5,
        )
    ]
    forced_ids = [
        item.asset_item_id
        for item in service._query_check_candidates(
            mode="failed",
            retry_after_days=7,
            max_retries=5,
            force=True,
        )
    ]

    assert ids == [eligible.asset_item_id]
    assert {
        eligible.asset_item_id,
        recent_item.asset_item_id,
        maxed.asset_item_id,
        disabled.asset_item_id,
    }.issubset(set(forced_ids))
    assert maxed.site_check_disabled_at is None


def test_link_screenshot_failed_candidates_respect_retry_policy(db_test):
    old = datetime.now(timezone.utc) - timedelta(days=8)
    recent = datetime.now(timezone.utc) - timedelta(days=1)
    eligible = _make_link(
        db_test,
        screenshot_status=ScreenshotSyncStatus.FAILED,
        screenshot_attempted_at=old,
        screenshot_retry_count=1,
    )
    recent_item = _make_link(
        db_test,
        screenshot_status=ScreenshotSyncStatus.FAILED,
        screenshot_attempted_at=recent,
        screenshot_retry_count=1,
    )
    maxed = _make_link(
        db_test,
        screenshot_status=ScreenshotSyncStatus.FAILED,
        screenshot_attempted_at=old,
        screenshot_retry_count=5,
    )
    disabled = _make_link(
        db_test,
        screenshot_status=ScreenshotSyncStatus.FAILED,
        screenshot_attempted_at=old,
        screenshot_retry_count=1,
        screenshot_disabled_at=old,
    )

    service = LinkScreenshotSyncService(session=db_test)

    ids = [
        item.asset_item_id
        for item in service._query_sync_candidates(
            mode="failed",
            retry_after_days=7,
            max_retries=5,
        )
    ]
    forced_ids = [
        item.asset_item_id
        for item in service._query_sync_candidates(
            mode="failed",
            retry_after_days=7,
            max_retries=5,
            force=True,
        )
    ]

    assert ids == [eligible.asset_item_id]
    assert {
        eligible.asset_item_id,
        recent_item.asset_item_id,
        maxed.asset_item_id,
        disabled.asset_item_id,
    }.issubset(set(forced_ids))
    assert maxed.screenshot_disabled_at is None


def test_youtube_thumbnail_failed_candidates_respect_retry_policy(db_test):
    old = datetime.now(timezone.utc) - timedelta(days=8)
    recent = datetime.now(timezone.utc) - timedelta(days=1)
    eligible = _make_youtube(
        db_test,
        status=ThumbnailSyncStatus.FAILED,
        attempted_at=old,
        retry_count=1,
    )
    recent_item = _make_youtube(
        db_test,
        status=ThumbnailSyncStatus.FAILED,
        attempted_at=recent,
        retry_count=1,
    )
    maxed = _make_youtube(
        db_test,
        status=ThumbnailSyncStatus.FAILED,
        attempted_at=old,
        retry_count=5,
    )
    disabled = _make_youtube(
        db_test,
        status=ThumbnailSyncStatus.FAILED,
        attempted_at=old,
        retry_count=1,
        disabled_at=old,
    )

    service = YoutubeThumbnailSyncService(session=db_test)

    ids = [
        item.asset_item_id
        for item in service._query_sync_candidates(
            mode="failed",
            retry_after_days=7,
            max_retries=5,
        )
    ]
    forced_ids = [
        item.asset_item_id
        for item in service._query_sync_candidates(
            mode="failed",
            retry_after_days=7,
            max_retries=5,
            force=True,
        )
    ]

    assert ids == [eligible.asset_item_id]
    assert {
        eligible.asset_item_id,
        recent_item.asset_item_id,
        maxed.asset_item_id,
        disabled.asset_item_id,
    }.issubset(set(forced_ids))
    assert maxed.thumbnail_disabled_at is None


def test_youtube_download_failed_candidates_respect_retry_policy(db_test):
    old = datetime.now(timezone.utc) - timedelta(days=8)
    recent = datetime.now(timezone.utc) - timedelta(days=1)
    eligible = _make_youtube_download(
        db_test,
        status=YoutubeDownloadStatus.FAILED,
        attempted_at=old,
        retry_count=1,
    )
    recent_item = _make_youtube_download(
        db_test,
        status=YoutubeDownloadStatus.FAILED,
        attempted_at=recent,
        retry_count=1,
    )
    maxed = _make_youtube_download(
        db_test,
        status=YoutubeDownloadStatus.FAILED,
        attempted_at=old,
        retry_count=5,
    )
    disabled = _make_youtube_download(
        db_test,
        status=YoutubeDownloadStatus.FAILED,
        attempted_at=old,
        retry_count=1,
        disabled_at=old,
    )
    not_requested = _make_youtube_download(
        db_test,
        status=YoutubeDownloadStatus.FAILED,
        attempted_at=old,
        retry_count=1,
        requested=False,
    )

    service = YoutubeDownloadService(session=db_test)

    ids = [
        item.asset_item_id
        for item in service._query_download_candidates(
            mode="failed",
            retry_after_days=7,
            max_retries=5,
        )
    ]
    forced_ids = [
        item.asset_item_id
        for item in service._query_download_candidates(
            mode="failed",
            retry_after_days=7,
            max_retries=5,
            force=True,
        )
    ]

    assert ids == [eligible.asset_item_id]
    assert {
        eligible.asset_item_id,
        recent_item.asset_item_id,
        maxed.asset_item_id,
        disabled.asset_item_id,
    }.issubset(set(forced_ids))
    assert not_requested.asset_item_id not in forced_ids
    assert maxed.download_disabled_at is None


def test_stale_candidates_respect_service_specific_timestamps(db_test, monkeypatch):
    old = datetime.now(timezone.utc) - timedelta(hours=48)
    recent = datetime.now(timezone.utc) - timedelta(hours=1)
    monkeypatch.setattr("fast_domain.config.config.assets.site_check_stale_after_hours", 24)
    monkeypatch.setattr("fast_domain.config.config.assets.screenshot_stale_after_hours", 24)
    monkeypatch.setattr("fast_domain.config.config.assets.thumbnail_stale_after_hours", 24)

    stale_site = _make_link(
        db_test,
        site_status=SiteCheckStatus.OK,
        site_attempted_at=old,
    )
    stale_site.site_checked_at = old
    recent_site = _make_link(
        db_test,
        site_status=SiteCheckStatus.OK,
        site_attempted_at=recent,
    )
    recent_site.site_checked_at = recent

    stale_screenshot = _make_link(
        db_test,
        screenshot_status=ScreenshotSyncStatus.SYNCED,
    )
    stale_screenshot.screenshot_synced_at = old
    recent_screenshot = _make_link(
        db_test,
        screenshot_status=ScreenshotSyncStatus.SYNCED,
    )
    recent_screenshot.screenshot_synced_at = recent
    failed_screenshot = _make_link(
        db_test,
        screenshot_status=ScreenshotSyncStatus.FAILED,
    )
    failed_screenshot.screenshot_synced_at = old

    stale_thumbnail = _make_youtube(
        db_test,
        status=ThumbnailSyncStatus.SYNCED,
    )
    stale_thumbnail.thumbnail_synced_at = old
    recent_thumbnail = _make_youtube(
        db_test,
        status=ThumbnailSyncStatus.SYNCED,
    )
    recent_thumbnail.thumbnail_synced_at = recent
    failed_thumbnail = _make_youtube(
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
    thumbnail_ids = [
        item.asset_item_id
        for item in YoutubeThumbnailSyncService(session=db_test)._query_sync_candidates(
            mode="stale",
        )
    ]

    assert stale_site.asset_item_id in site_ids
    assert recent_site.asset_item_id not in site_ids
    assert stale_screenshot.asset_item_id in screenshot_ids
    assert recent_screenshot.asset_item_id not in screenshot_ids
    assert failed_screenshot.asset_item_id not in screenshot_ids
    assert stale_thumbnail.asset_item_id in thumbnail_ids
    assert recent_thumbnail.asset_item_id not in thumbnail_ids
    assert failed_thumbnail.asset_item_id not in thumbnail_ids
