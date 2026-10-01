from datetime import datetime, timezone

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel
from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    YoutubeDownloadStatus,
)
from fast_domain.assets.services.link_screenshot_sync_service import (
    LinkScreenshotSyncService,
)
from fast_domain.assets.services.link_site_check_service import LinkSiteCheckService
from fast_domain.assets.services.youtube_download_service import YoutubeDownloadService
from fast_domain.assets.services.youtube_thumbnail_sync_service import (
    YoutubeThumbnailSyncService,
)


def _make_asset(db_test, *, asset_type: AssetType, identity_key: str, deleted: bool):
    asset = AssetItemModel(
        title=identity_key,
        type=asset_type,
        identity_type=f"maintenance_{asset_type.value}",
        identity_key=identity_key,
        meta={},
        storage_path="",
        size_bytes=0,
        note="",
    )
    db_test.add(asset)
    db_test.flush()

    if asset_type == AssetType.YOUTUBE:
        video_id = f"v{asset.id:010d}"
        db_test.add(
            AssetItemYoutubeModel(
                asset_item_id=asset.id,
                video_id=video_id,
                youtube_url=f"https://www.youtube.com/watch?v={video_id}",
                thumbnail_url=f"https://img.youtube.com/vi/{video_id}/hqdefault.jpg",
                download_requested=True,
                download_status=YoutubeDownloadStatus.NONE,
            )
        )
    else:
        db_test.add(
            AssetItemLinkModel(
                asset_item_id=asset.id,
                url=f"https://example.com/{identity_key}",
                link_type="other",
            )
        )

    db_test.flush()
    if deleted:
        asset.deleted_at = datetime.now(timezone.utc)
        db_test.flush()
    return asset


def test_maintenance_candidates_exclude_soft_deleted_assets(db_test):
    active_youtube = _make_asset(
        db_test,
        asset_type=AssetType.YOUTUBE,
        identity_key="active-youtube-maintenance",
        deleted=False,
    )
    deleted_youtube = _make_asset(
        db_test,
        asset_type=AssetType.YOUTUBE,
        identity_key="deleted-youtube-maintenance",
        deleted=True,
    )
    active_link = _make_asset(
        db_test,
        asset_type=AssetType.LINK,
        identity_key="active-link-maintenance",
        deleted=False,
    )
    deleted_link = _make_asset(
        db_test,
        asset_type=AssetType.LINK,
        identity_key="deleted-link-maintenance",
        deleted=True,
    )

    download_candidates = YoutubeDownloadService(db_test)._query_download_candidates(
        mode="new"
    )
    thumbnail_candidates = YoutubeThumbnailSyncService(db_test)._query_sync_candidates(
        mode="new"
    )
    site_candidates = LinkSiteCheckService(db_test)._query_check_candidates(mode="new")
    screenshot_candidates = LinkScreenshotSyncService(db_test)._query_sync_candidates(
        mode="new"
    )

    assert set(download_candidates) == {active_youtube.id}
    assert set(thumbnail_candidates) == {active_youtube.id}
    assert {link.asset_item_id for link in site_candidates} == {active_link.id}
    assert {link.asset_item_id for link in screenshot_candidates} == {active_link.id}
    assert deleted_youtube.id not in download_candidates
    assert deleted_youtube.id not in thumbnail_candidates
    assert deleted_link.id not in {link.asset_item_id for link in site_candidates}
    assert deleted_link.id not in {link.asset_item_id for link in screenshot_candidates}


def test_explicit_maintenance_ids_skip_soft_deleted_assets(db_test):
    deleted_youtube = _make_asset(
        db_test,
        asset_type=AssetType.YOUTUBE,
        identity_key="deleted-youtube-explicit",
        deleted=True,
    )
    deleted_link = _make_asset(
        db_test,
        asset_type=AssetType.LINK,
        identity_key="deleted-link-explicit",
        deleted=True,
    )

    download_result = YoutubeDownloadService(db_test).download_assets(
        asset_ids=[deleted_youtube.id]
    )
    thumbnail_result = YoutubeThumbnailSyncService(db_test).sync_thumbnails(
        asset_ids=[deleted_youtube.id]
    )
    site_result = LinkSiteCheckService(db_test).check_sites(asset_ids=[deleted_link.id])
    screenshot_result = LinkScreenshotSyncService(db_test).sync_screenshots(
        asset_ids=[deleted_link.id]
    )

    assert [(result.asset_id, result.status) for result in download_result] == [
        (deleted_youtube.id, "skipped_deleted")
    ]
    assert [(result.asset_id, result.status) for result in thumbnail_result] == [
        (deleted_youtube.id, "skipped_deleted")
    ]
    assert [(result.asset_id, result.status) for result in site_result] == [
        (deleted_link.id, "skipped_deleted")
    ]
    assert [(result.asset_id, result.status) for result in screenshot_result] == [
        (deleted_link.id, "skipped_deleted")
    ]
