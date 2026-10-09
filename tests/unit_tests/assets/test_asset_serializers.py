from datetime import datetime, timezone

from fast_domain.assets.models.asset_item import (
    AssetLicenseStatus,
    AssetType,
    AssetVisibility,
)
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel
from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    YoutubeDownloadMode,
    YoutubeDownloadStatus,
)
from fast_domain.assets.serializers import serialize_asset_item, serialize_asset_tag
from tests.fixtures.assets import make_test_asset_item


def test_serialize_asset_tag_returns_minimal_shape():
    tag = AssetItemTagModel(id=7, name="featured")

    assert serialize_asset_tag(tag) == {
        "id": 7,
        "name": "featured",
    }


def test_serialize_asset_item_includes_link_fields_and_tags():
    asset = make_test_asset_item(
        id=10,
        title="Official link",
        type=AssetType.LINK,
        storage_path="",
        size_bytes=0,
        note="memo",
        meta={"source": "test"},
    )
    asset.link = AssetItemLinkModel(
        id=20,
        asset_item_id=10,
        url="https://example.com",
        link_type="official_site",
        site_name="Example",
        description="desc",
    )
    asset.tags = [
        AssetItemTagModel(id=1, name="featured"),
        AssetItemTagModel(id=2, name="external"),
    ]

    data = serialize_asset_item(asset)

    assert data["id"] == 10
    assert data["type"] == "link"
    assert data["url"] == "https://example.com"
    assert data["link_type"] == "official_site"
    assert data["site_name"] == "Example"
    assert data["description"] == "desc"
    assert data["type_id"] == 20
    assert data["verification_status"] == "not_required"
    assert data["verified_at"] is None
    assert data["verification_error"] == ""
    assert data["license_status"] == "unknown"
    assert data["license_url"] == ""
    assert data["license_note"] == ""
    assert data["attribution"] == ""
    assert data["content_url"] is None
    assert data["visibility"] == AssetVisibility.AUTHENTICATED.value
    assert data["tags"] == [
        {"id": 1, "name": "featured"},
        {"id": 2, "name": "external"},
    ]


def test_serialize_asset_item_includes_deleted_at():
    deleted_at = datetime(2026, 3, 15, 1, 2, 3, tzinfo=timezone.utc)
    asset = make_test_asset_item(
        id=11,
        title="Deleted link",
        type=AssetType.LINK,
        storage_path="",
        size_bytes=0,
        note="",
        meta={},
    )
    asset.deleted_at = deleted_at

    data = serialize_asset_item(asset)

    assert data["deleted_at"] == deleted_at.isoformat()
    assert data["verification_status"] == "not_required"


def test_serialize_asset_item_hides_legacy_verification_error_details():
    asset = make_test_asset_item(
        id=12,
        title="Legacy failure",
        type=AssetType.IMAGE,
        storage_path="assets/general/legacy.png",
        size_bytes=1,
        note="",
        meta={},
        verification_error="ffprobe failed for /private/storage/legacy.png",
    )

    data = serialize_asset_item(asset)

    assert data["verification_error"] == "VerificationError"
    assert "/private/storage" not in data["verification_error"]


def test_serialize_asset_item_returns_empty_tags_for_untagged_asset():
    asset = make_test_asset_item(
        id=111,
        title="Untagged link",
        type=AssetType.LINK,
        storage_path="",
        size_bytes=0,
        note="",
        meta={},
    )
    asset.tags = []

    data = serialize_asset_item(asset)

    assert data["tags"] == []


def test_serialize_asset_item_includes_content_url_for_file_backed_assets():
    asset = make_test_asset_item(
        id=12,
        title="Poster",
        type=AssetType.IMAGE,
        storage_path="assets/general/poster.png",
        size_bytes=123,
        note="",
        meta={},
        visibility=AssetVisibility.PUBLIC,
    )

    data = serialize_asset_item(asset)

    assert data["content_url"] == "/media/assets/12"
    assert data["visibility"] == AssetVisibility.PUBLIC.value


def test_serialize_deleted_file_backed_asset_omits_content_url():
    asset = make_test_asset_item(
        id=13,
        title="Deleted poster",
        type=AssetType.IMAGE,
        storage_path="assets/general/deleted-poster.png",
        size_bytes=123,
        note="",
        meta={},
    )
    asset.deleted_at = datetime(2026, 4, 30, 1, 2, 3, tzinfo=timezone.utc)

    data = serialize_asset_item(asset)

    assert data["content_url"] is None
    assert asset.storage_path == "assets/general/deleted-poster.png"


def test_serialize_youtube_asset_includes_thumbnail_content_url():
    requested_at = datetime(2026, 4, 30, 1, 2, 3, tzinfo=timezone.utc)
    started_at = datetime(2026, 4, 30, 1, 3, 3, tzinfo=timezone.utc)
    finished_at = datetime(2026, 4, 30, 1, 4, 3, tzinfo=timezone.utc)
    progress_updated_at = datetime(2026, 4, 30, 1, 3, 30, tzinfo=timezone.utc)
    asset = make_test_asset_item(
        id=20,
        title="YT video",
        type=AssetType.YOUTUBE,
        storage_path="",
        size_bytes=0,
        note="",
        meta={},
    )
    asset.youtube = AssetItemYoutubeModel(
        id=30,
        asset_item_id=20,
        video_id="abc123",
        youtube_url="https://www.youtube.com/watch?v=abc123",
        channel_name="Test",
        duration_ms=60000,
        thumbnail_url="https://img.youtube.com/vi/abc123/hqdefault.jpg",
        thumbnail_storage_path="assets/general/thumb.jpg",
        thumbnail_sync_status="synced",
        download_requested=True,
        download_mode=YoutubeDownloadMode.AUDIO_ONLY,
        download_status=YoutubeDownloadStatus.DOWNLOADED,
        download_task_log_id=42,
        download_arq_job_id="job-42",
        download_audio_storage_path="assets/youtube/audio.m4a",
        download_audio_size_bytes=1234,
        download_requested_at=requested_at,
        download_started_at=started_at,
        download_finished_at=finished_at,
        download_progress_percent=42.5,
        download_progress_stage="audio",
        download_progress_updated_at=progress_updated_at,
    )

    data = serialize_asset_item(asset)

    assert data["thumbnail_content_url"] == "/media/assets/20/thumbnail"
    assert data["thumbnail_sync_status"] == "synced"
    assert data["download_requested"] is True
    assert data["download_mode"] == "audio_only"
    assert data["download_status"] == "downloaded"
    assert data["download_task_log_id"] == 42
    assert data["download_arq_job_id"] == "job-42"
    assert data["download_content_url"] is None
    assert data["download_audio_content_url"] == "/media/assets/20/download/audio"
    assert data["download_video_content_url"] is None
    assert data["download_requested_at"] == requested_at.isoformat()
    assert data["download_started_at"] == started_at.isoformat()
    assert data["download_finished_at"] == finished_at.isoformat()
    assert data["download_error"] == ""
    assert data["download_progress_percent"] == 42.5
    assert data["download_progress_stage"] == "audio"
    assert data["download_progress_updated_at"] == progress_updated_at.isoformat()
    assert data["video_id"] == "abc123"
    assert data["type_id"] == 30


def test_serialize_youtube_asset_thumbnail_content_url_none_when_no_path():
    asset = make_test_asset_item(
        id=21,
        title="YT no thumb",
        type=AssetType.YOUTUBE,
        storage_path="",
        size_bytes=0,
        note="",
        meta={},
    )
    asset.youtube = AssetItemYoutubeModel(
        id=31,
        asset_item_id=21,
        video_id="xyz789",
        youtube_url="https://www.youtube.com/watch?v=xyz789",
        channel_name="Test",
        duration_ms=30000,
        thumbnail_url="https://img.youtube.com/vi/xyz789/hqdefault.jpg",
        thumbnail_storage_path=None,
        thumbnail_sync_status="none",
    )

    data = serialize_asset_item(asset)

    assert data["thumbnail_content_url"] is None
    assert data["thumbnail_sync_status"] == "none"
    assert data["download_progress_percent"] is None
    assert data["download_progress_stage"] is None
    assert data["download_progress_updated_at"] is None


def test_serialize_deleted_youtube_asset_omits_media_content_urls():
    asset = make_test_asset_item(
        id=22,
        title="Deleted YT video",
        type=AssetType.YOUTUBE,
        storage_path="",
        size_bytes=0,
        note="",
        meta={},
    )
    asset.deleted_at = datetime(2026, 4, 30, 1, 2, 3, tzinfo=timezone.utc)
    asset.youtube = AssetItemYoutubeModel(
        id=32,
        asset_item_id=22,
        video_id="deleted123",
        youtube_url="https://www.youtube.com/watch?v=deleted123",
        channel_name="Test",
        duration_ms=30000,
        thumbnail_url="https://img.youtube.com/vi/deleted123/hqdefault.jpg",
        thumbnail_storage_path="assets/youtube/deleted-thumb.jpg",
        download_storage_path="assets/youtube/deleted-download.mkv",
        download_audio_storage_path="assets/youtube/deleted-audio.m4a",
        download_video_storage_path="assets/youtube/deleted-video.mp4",
    )

    data = serialize_asset_item(asset)

    assert data["thumbnail_content_url"] is None
    assert data["download_content_url"] is None
    assert data["download_audio_content_url"] is None
    assert data["download_video_content_url"] is None
    assert asset.youtube.thumbnail_storage_path == "assets/youtube/deleted-thumb.jpg"
    assert asset.youtube.download_storage_path == "assets/youtube/deleted-download.mkv"
    assert asset.youtube.download_audio_storage_path == "assets/youtube/deleted-audio.m4a"
    assert asset.youtube.download_video_storage_path == "assets/youtube/deleted-video.mp4"


def test_serialize_deleted_link_asset_omits_screenshot_content_url():
    asset = make_test_asset_item(
        id=23,
        title="Deleted link",
        type=AssetType.LINK,
        storage_path="",
        size_bytes=0,
        note="",
        meta={},
    )
    asset.deleted_at = datetime(2026, 4, 30, 1, 2, 3, tzinfo=timezone.utc)
    asset.link = AssetItemLinkModel(
        id=33,
        asset_item_id=23,
        url="https://example.com",
        screenshot_storage_path="assets/links/deleted-screenshot.png",
    )

    data = serialize_asset_item(asset)

    assert data["screenshot_content_url"] is None
    assert asset.link.screenshot_storage_path == "assets/links/deleted-screenshot.png"


def test_serialize_asset_item_includes_source_field():
    asset = make_test_asset_item(
        id=30,
        title="Source test",
        type=AssetType.IMAGE,
        storage_path="assets/general/img.png",
        size_bytes=64,
        note="",
        meta={},
        source="ani_dani",
    )

    data = serialize_asset_item(asset)

    assert data["source"] == "ani_dani"


def test_serialize_asset_item_source_defaults_to_empty_string():
    asset = make_test_asset_item(
        id=31,
        title="No source",
        type=AssetType.IMAGE,
        storage_path="assets/general/img.png",
        size_bytes=64,
        note="",
        meta={},
    )

    data = serialize_asset_item(asset)

    assert data["source"] == ""


def test_serialize_asset_item_includes_license_metadata():
    asset = make_test_asset_item(
        id=32,
        title="Licensed image",
        type=AssetType.IMAGE,
        storage_path="assets/general/img.png",
        size_bytes=64,
        note="",
        meta={},
    )
    asset.license_status = AssetLicenseStatus.APPROVED
    asset.license_url = "https://example.com/license"
    asset.license_note = "cleared for commercial use"
    asset.attribution = "Photo by Example"

    data = serialize_asset_item(asset)

    assert data["license_status"] == "approved"
    assert data["license_url"] == "https://example.com/license"
    assert data["license_note"] == "cleared for commercial use"
    assert data["attribution"] == "Photo by Example"


def test_serialize_asset_item_license_status_defaults_to_unknown():
    asset = make_test_asset_item(
        id=33,
        title="Unset license",
        type=AssetType.IMAGE,
        storage_path="assets/general/img.png",
        size_bytes=64,
        note="",
        meta={},
    )

    data = serialize_asset_item(asset)

    assert data["license_status"] == "unknown"
    assert data["license_url"] == ""
    assert data["license_note"] == ""
    assert data["attribution"] == ""
