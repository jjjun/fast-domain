from datetime import datetime, timezone

from fast_domain.assets.models.asset_item import AssetType
from fast_domain.assets.services.asset_purge_service import (
    iter_referenced_storage_paths,
)
from tests.fixtures.assets import (
    make_test_asset_item,
    persist_link_asset,
    persist_youtube_asset,
)


async def test_iter_referenced_storage_paths_returns_active_asset_files(db_test):
    file_asset = make_test_asset_item(
        title="File-backed asset",
        type=AssetType.AUDIO,
        storage_path="assets/audio.mp3",
        size_bytes=1,
        note="",
        meta={},
    )
    db_test.add(file_asset)
    await persist_youtube_asset(
        db_test,
        youtube_fields={
            "thumbnail_storage_path": "assets/youtube-thumbnail.jpg",
            "download_storage_path": "assets/youtube-download.mp4",
            "download_audio_storage_path": "assets/youtube-audio.m4a",
            "download_video_storage_path": "assets/youtube-video.mp4",
        },
    )
    await persist_link_asset(
        db_test,
        link_fields={"screenshot_storage_path": "assets/link-screenshot.png"},
    )
    await persist_youtube_asset(
        db_test,
        asset_fields={"deleted_at": datetime.now(timezone.utc)},
        youtube_fields={"thumbnail_storage_path": "assets/deleted-thumbnail.jpg"},
    )

    paths = set(iter_referenced_storage_paths(db_test))

    assert paths == {
        "assets/audio.mp3",
        "assets/youtube-thumbnail.jpg",
        "assets/youtube-download.mp4",
        "assets/youtube-audio.m4a",
        "assets/youtube-video.mp4",
        "assets/link-screenshot.png",
    }
