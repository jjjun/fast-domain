from datetime import datetime, timedelta, timezone
from pathlib import Path

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_image import AssetItemImageModel
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel
from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel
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


def test_delete_single_file_refuses_paths_outside_upload_root(db_test, tmp_path):
    upload_root = tmp_path / "uploads"
    upload_root.mkdir()
    outside_file = tmp_path / "outside.txt"
    outside_file.write_bytes(b"keep")

    service = AssetPurgeService(db_test, retention_days=3, upload_root=upload_root)

    assert service._delete_single_file(str(outside_file)) is False
    assert service._delete_single_file("../outside.txt") is False
    assert outside_file.exists() is True


def test_delete_single_file_retries_transient_file_lock(db_test, tmp_path, monkeypatch):
    upload_root = tmp_path / "uploads"
    file_path = upload_root / "assets" / "youtube" / "locked.mp4"
    file_path.parent.mkdir(parents=True)
    file_path.write_bytes(b"video")
    original_unlink = Path.unlink
    attempts = {"count": 0}

    def flaky_unlink(self, *args, **kwargs):
        if self == file_path and attempts["count"] < 2:
            attempts["count"] += 1
            raise PermissionError("file is temporarily locked")
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", flaky_unlink)
    service = AssetPurgeService(
        db_test,
        retention_days=3,
        upload_root=upload_root,
        file_delete_retry_delay_seconds=0,
    )

    assert service._delete_single_file("assets/youtube/locked.mp4") is True
    assert attempts["count"] == 2
    assert file_path.exists() is False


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
