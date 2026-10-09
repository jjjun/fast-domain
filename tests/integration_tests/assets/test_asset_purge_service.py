from datetime import datetime, timedelta, timezone

import pytest

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_image import AssetItemImageModel
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel
from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    ThumbnailSyncStatus,
)
from fast_domain.assets.services.asset_create_service import AssetCreateService
from fast_domain.assets.services.asset_purge_service import AssetPurgeService
from tests.fixtures.assets import make_test_asset_item


def test_list_candidate_ids_respects_retention_window(db_test, tmp_path):
    old_asset = make_test_asset_item(title="old", type=AssetType.LINK, storage_path="")
    recent_asset = make_test_asset_item(title="recent", type=AssetType.LINK, storage_path="")
    active_asset = make_test_asset_item(title="active", type=AssetType.LINK, storage_path="")
    db_test.add_all([old_asset, recent_asset, active_asset])
    db_test.flush()

    old_asset.deleted_at = datetime.now(timezone.utc) - timedelta(days=5)
    recent_asset.deleted_at = datetime.now(timezone.utc) - timedelta(days=1)
    db_test.commit()

    service = AssetPurgeService(db_test, retention_days=3, upload_root=tmp_path)
    assert service.list_candidate_ids() == [old_asset.id]


def test_build_cutoff_returns_aware_utc_for_default_and_naive_now(db_test, tmp_path):
    service = AssetPurgeService(db_test, retention_days=3, upload_root=tmp_path)

    default_cutoff = service.build_cutoff()
    naive_now = datetime(2025, 1, 10, 12)
    naive_cutoff = service.build_cutoff(now=naive_now)

    assert default_cutoff.tzinfo == timezone.utc
    assert naive_cutoff == datetime(2025, 1, 7, 12, tzinfo=timezone.utc)


def test_list_candidate_ids_respects_utc_retention_boundary(db_test, tmp_path):
    now = datetime(2025, 1, 10, 12, tzinfo=timezone.utc)
    recent_asset = make_test_asset_item(title="recent", type=AssetType.LINK, storage_path="")
    old_asset = make_test_asset_item(title="old", type=AssetType.LINK, storage_path="")
    db_test.add_all([recent_asset, old_asset])
    db_test.flush()

    recent_asset.deleted_at = now - timedelta(days=3) + timedelta(hours=1)
    old_asset.deleted_at = now - timedelta(days=3, hours=1)
    db_test.commit()

    service = AssetPurgeService(db_test, retention_days=3, upload_root=tmp_path)

    assert service.list_candidate_ids(now=now) == [old_asset.id]


def test_purge_asset_deletes_file_and_record(db_test, tmp_path):
    file_path = tmp_path / "assets" / "general" / "thumb.jpg"
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_bytes(b"image-bytes")

    asset = make_test_asset_item(
        title="thumb",
        type=AssetType.IMAGE,
        storage_path="assets/general/thumb.jpg",
        size_bytes=11,
    )
    db_test.add(asset)
    db_test.flush()
    db_test.add(AssetItemImageModel(asset_item_id=asset.id, width=100, height=100))
    asset.deleted_at = datetime.now(timezone.utc) - timedelta(days=5)
    db_test.commit()

    service = AssetPurgeService(db_test, retention_days=3, upload_root=tmp_path)
    result = service.purge_asset(asset.id)

    assert result.status == "purged"
    assert result.file_deleted is True
    assert file_path.exists() is False
    assert db_test.get(AssetItemModel, asset.id) is None


def test_purge_asset_is_idempotent_when_record_or_file_is_missing(db_test, tmp_path):
    asset = make_test_asset_item(
        title="orphan-file",
        type=AssetType.IMAGE,
        storage_path="assets/general/missing.jpg",
        size_bytes=11,
    )
    db_test.add(asset)
    db_test.flush()
    db_test.add(AssetItemImageModel(asset_item_id=asset.id, width=100, height=100))
    asset.deleted_at = datetime.now(timezone.utc) - timedelta(days=5)
    db_test.commit()

    service = AssetPurgeService(db_test, retention_days=3, upload_root=tmp_path)

    first = service.purge_asset(asset.id)
    second = service.purge_asset(asset.id)

    assert first.status == "purged"
    assert first.file_deleted is False
    assert second.status == "already_purged"






def test_purge_youtube_asset_deletes_download_files(db_test, tmp_path):
    audio_path = tmp_path / "assets" / "youtube" / "audio.m4a"
    video_path = tmp_path / "assets" / "youtube" / "video.mp4"
    audio_path.parent.mkdir(parents=True, exist_ok=True)
    audio_path.write_bytes(b"audio")
    video_path.write_bytes(b"video")

    asset = make_test_asset_item(
        title="youtube",
        type=AssetType.YOUTUBE,
        storage_path="",
        size_bytes=0,
    )
    db_test.add(asset)
    db_test.flush()
    db_test.add(
        AssetItemYoutubeModel(
            asset_item_id=asset.id,
            video_id="abc123xyz00",
            youtube_url="https://www.youtube.com/watch?v=abc123xyz00",
            channel_name="Test",
            duration_ms=1000,
            thumbnail_url="",
            download_audio_storage_path="assets/youtube/audio.m4a",
            download_video_storage_path="assets/youtube/video.mp4",
        )
    )
    asset.deleted_at = datetime.now(timezone.utc) - timedelta(days=5)
    db_test.commit()

    service = AssetPurgeService(db_test, retention_days=3, upload_root=tmp_path)
    result = service.purge_asset(asset.id)

    assert result.status == "purged"
    assert result.file_deleted is True
    assert audio_path.exists() is False
    assert video_path.exists() is False


def test_purge_link_asset_deletes_screenshot_file(db_test, tmp_path):
    screenshot_path = tmp_path / "assets" / "links" / "screenshot.png"
    screenshot_path.parent.mkdir(parents=True, exist_ok=True)
    screenshot_path.write_bytes(b"screenshot")

    asset = make_test_asset_item(
        title="link",
        type=AssetType.LINK,
        storage_path="",
        size_bytes=0,
    )
    db_test.add(asset)
    db_test.flush()
    db_test.add(
        AssetItemLinkModel(
            asset_item_id=asset.id,
            url="https://example.com",
            screenshot_storage_path="assets/links/screenshot.png",
        )
    )
    asset.deleted_at = datetime.now(timezone.utc) - timedelta(days=5)
    db_test.commit()

    service = AssetPurgeService(db_test, retention_days=3, upload_root=tmp_path)
    result = service.purge_asset(asset.id)

    assert result.status == "purged"
    assert result.file_deleted is True
    assert screenshot_path.exists() is False


@pytest.mark.parametrize(
    "reference_field",
    [
        "storage_path",
        "thumbnail_storage_path",
        "download_storage_path",
        "download_audio_storage_path",
        "download_video_storage_path",
        "screenshot_storage_path",
    ],
)
def test_purge_preserves_file_referenced_by_active_asset(
    db_test,
    tmp_path,
    reference_field,
):
    storage_path = "assets/shared/referenced.jpg"
    file_path = tmp_path / storage_path
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_bytes(b"shared file")

    deleted_asset = make_test_asset_item(
        title="deleted-youtube",
        type=AssetType.YOUTUBE,
        storage_path="",
        size_bytes=0,
    )
    db_test.add(deleted_asset)
    db_test.flush()
    db_test.add(
        AssetItemYoutubeModel(
            asset_item_id=deleted_asset.id,
            video_id="deletedvideo1",
            youtube_url="https://www.youtube.com/watch?v=deletedvideo1",
            thumbnail_storage_path=storage_path,
        )
    )
    deleted_asset.deleted_at = datetime.now(timezone.utc) - timedelta(days=5)

    if reference_field == "storage_path":
        active_asset = make_test_asset_item(
            title="active-file-asset",
            type=AssetType.IMAGE,
            storage_path=storage_path,
            size_bytes=11,
        )
        db_test.add(active_asset)
    elif reference_field == "screenshot_storage_path":
        active_asset = make_test_asset_item(
            title="active-link-asset",
            type=AssetType.LINK,
            storage_path="",
            size_bytes=0,
        )
        db_test.add(active_asset)
        db_test.flush()
        db_test.add(
            AssetItemLinkModel(
                asset_item_id=active_asset.id,
                url="https://example.com/active-link",
                screenshot_storage_path=storage_path,
            )
        )
    else:
        active_asset = make_test_asset_item(
            title="active-youtube-asset",
            type=AssetType.YOUTUBE,
            storage_path="",
            size_bytes=0,
        )
        db_test.add(active_asset)
        db_test.flush()
        db_test.add(
            AssetItemYoutubeModel(
                asset_item_id=active_asset.id,
                video_id="activevideo1",
                youtube_url="https://www.youtube.com/watch?v=activevideo1",
                **{reference_field: storage_path},
            )
        )
    db_test.commit()

    service = AssetPurgeService(db_test, retention_days=3, upload_root=tmp_path)
    result = service.purge_asset(deleted_asset.id)

    assert result.status == "purged"
    assert result.file_deleted is False
    assert file_path.is_file()


async def test_purge_deleted_youtube_keeps_thumbnail_referenced_by_create_or_get_duplicate(
    db_test,
    tmp_path,
):
    metadata = {
        "video_id": "dQw4w9WgXcQ",
        "youtube_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "channel_name": "Test Channel",
        "duration_ms": 1000,
        "thumbnail_url": "https://img.youtube.com/vi/dQw4w9WgXcQ/hqdefault.jpg",
    }
    create_service = AssetCreateService()
    deleted_asset, _ = await create_service.get_or_create_youtube_asset(
        db_test,
        video_id=metadata["video_id"],
        source="test-ingestion",
        metadata=metadata,
    )
    storage_path = "assets/youtube/yt_thumb_dQw4w9WgXcQ.jpg"
    file_path = tmp_path / storage_path
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_bytes(b"manual thumbnail")
    deleted_asset.youtube.thumbnail_storage_path = storage_path
    deleted_asset.deleted_at = datetime.now(timezone.utc) - timedelta(days=5)
    db_test.commit()

    active_asset, _ = await create_service.get_or_create_youtube_asset(
        db_test,
        video_id=metadata["video_id"],
        source="test-ingestion",
        metadata=metadata,
    )
    assert active_asset.id != deleted_asset.id
    active_youtube = (
        db_test.query(AssetItemYoutubeModel)
        .filter(AssetItemYoutubeModel.asset_item_id == active_asset.id)
        .one()
    )
    # Model a legacy deterministic filename shared by both rows.
    active_youtube.thumbnail_storage_path = storage_path
    active_youtube.thumbnail_sync_status = ThumbnailSyncStatus.MANUAL
    db_test.commit()

    service = AssetPurgeService(db_test, retention_days=3, upload_root=tmp_path)
    result = service.purge_asset(deleted_asset.id)

    assert result.status == "purged"
    assert result.file_deleted is False
    assert file_path.is_file()
    assert active_asset.deleted_at is None
    db_test.refresh(active_youtube)
    assert active_youtube.thumbnail_storage_path == storage_path
