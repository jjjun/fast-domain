from datetime import datetime, timezone
from io import BytesIO
from unittest.mock import AsyncMock

import pytest
from fastapi import UploadFile

from fast_domain.assets.models.asset_item import (
    AssetItemModel,
    AssetType,
    AssetVerificationStatus,
    AssetVisibility,
)
from fast_domain.assets.models.asset_item_image import AssetItemImageModel
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel
from fast_domain.assets.models.asset_item_video import AssetItemVideoModel
from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    YoutubeDownloadMode,
)
from fast_domain.assets.services.asset_create_service import AssetCreateService
from fast_domain.assets.services.asset_identity_service import AssetIdentityService
from fast_domain.assets.strategies.link_strategy import LinkStrategy
from fast_domain.assets.strategies.youtube_strategy import YoutubeStrategy
from fast_domain.config import config
from fast_domain.exceptions import DuplicateResourceError, ValidationError

pytestmark = pytest.mark.anyio

_MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x02\x00\x00\x00\x03"
    b"\x08\x02\x00\x00\x00\x12\x16\xf1M\x00\x00\x00\x16IDATx\x9cc\xfc\xcf"
    b"\xc0\xc0\xc0\xc0\xc0\xc4\xc0\xc0\xc0\x00\x00\r\x1d\x01\x03j\xc2\x9b\xe9"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _add_youtube_asset(
    db_test,
    *,
    video_id: str,
    title: str = "Existing Video",
    source: str = "first-domain",
    deleted: bool = False,
) -> AssetItemModel:
    asset = AssetItemModel(
        title=title,
        type=AssetType.YOUTUBE,
        identity_type="video_id",
        identity_key=video_id,
        meta={"existing": True},
        storage_path="",
        size_bytes=0,
        note="existing note",
        verification_status=AssetVerificationStatus.NOT_REQUIRED,
        visibility=AssetVisibility.AUTHENTICATED,
        source=source,
    )
    if deleted:
        asset.deleted_at = datetime.now(timezone.utc)
    db_test.add(asset)
    db_test.flush()
    asset.youtube = AssetItemYoutubeModel(
        asset_item_id=asset.id,
        video_id=video_id,
        youtube_url=f"https://www.youtube.com/watch?v={video_id}",
        channel_name="Existing Channel",
        duration_ms=1000,
        thumbnail_url=f"https://img.youtube.com/vi/{video_id}/maxresdefault.jpg",
    )
    db_test.add(asset.youtube)
    db_test.flush()
    return asset


def _add_link_asset(
    db_test,
    *,
    url: str,
    title: str = "Existing Link",
    source: str = "first-domain",
) -> AssetItemModel:
    identity_type, identity_key = AssetIdentityService.build_link_identity(url)
    asset = AssetItemModel(
        title=title,
        type=AssetType.LINK,
        identity_type=identity_type,
        identity_key=identity_key,
        meta={"existing": True},
        storage_path="",
        size_bytes=0,
        note="existing note",
        verification_status=AssetVerificationStatus.NOT_REQUIRED,
        visibility=AssetVisibility.AUTHENTICATED,
        source=source,
    )
    db_test.add(asset)
    db_test.flush()
    asset.link = AssetItemLinkModel(
        asset_item_id=asset.id,
        url=url,
        link_type="news",
        site_name="Existing Site",
        description="Existing description",
    )
    db_test.add(asset.link)
    db_test.flush()
    return asset


async def test_find_existing_asset_filters_type_and_deleted_rows(db_test):
    active = _add_youtube_asset(db_test, video_id="dQw4w9WgXcQ")
    _add_youtube_asset(db_test, video_id="Tvx-jhw2WJY", deleted=True)
    db_test.commit()

    found = AssetIdentityService.find_existing_asset(
        db_test,
        identity_type="video_id",
        identity_key="dQw4w9WgXcQ",
        type=AssetType.YOUTUBE,
    )
    deleted = AssetIdentityService.find_existing_asset(
        db_test,
        identity_type="video_id",
        identity_key="Tvx-jhw2WJY",
        type=AssetType.YOUTUBE,
    )
    included_deleted = AssetIdentityService.find_existing_asset(
        db_test,
        identity_type="video_id",
        identity_key="Tvx-jhw2WJY",
        type=AssetType.YOUTUBE,
        include_deleted=True,
    )

    assert found.id == active.id
    assert found.youtube.video_id == "dQw4w9WgXcQ"
    assert deleted is None
    assert included_deleted is not None


async def test_get_or_create_youtube_asset_reuses_active_asset_without_source_overwrite(
    db_test,
    monkeypatch: pytest.MonkeyPatch,
):
    existing = _add_youtube_asset(db_test, video_id="dQw4w9WgXcQ")
    db_test.commit()
    metadata_mock = AsyncMock()
    monkeypatch.setattr(YoutubeStrategy, "fetch_metadata_async", metadata_mock)

    asset, metadata = await AssetCreateService().get_or_create_youtube_asset(
        db_test,
        video_url="https://youtu.be/dQw4w9WgXcQ",
        source="second-domain",
        title="Ignored Title",
    )

    assert asset.id == existing.id
    assert asset.title == "Existing Video"
    assert asset.source == "first-domain"
    assert asset.note == "existing note"
    assert asset.visibility == AssetVisibility.AUTHENTICATED
    assert asset.meta == {"existing": True}
    assert asset.youtube.channel_name == "Existing Channel"
    assert asset.youtube.duration_ms == 1000
    assert metadata["video_id"] == "dQw4w9WgXcQ"
    metadata_mock.assert_not_called()


async def test_get_or_create_youtube_asset_uses_configured_metadata_fetcher(
    db_test,
    monkeypatch: pytest.MonkeyPatch,
):
    def fake_youtube_metadata_fetcher(video_id: str):
        assert video_id == "dQw4w9WgXcQ"
        return {
            "title": "Fetched YouTube Title",
            "channel_title": "Fetched Channel",
            "duration_seconds": 212,
            "thumbnail_url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg",
        }

    monkeypatch.setattr(config.assets, "youtube_api_key", "dummy-api-key")
    monkeypatch.setattr(config.assets, "youtube_metadata_fetcher", fake_youtube_metadata_fetcher)

    asset, metadata = await AssetCreateService().get_or_create_youtube_asset(
        db_test,
        video_url="https://youtu.be/dQw4w9WgXcQ",
        source="video-domain",
    )

    assert asset.title == "Fetched YouTube Title"
    assert asset.source == "video-domain"
    assert asset.youtube.video_id == "dQw4w9WgXcQ"
    assert asset.youtube.youtube_url == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert asset.youtube.channel_name == "Fetched Channel"
    assert asset.youtube.duration_ms == 212000
    assert asset.youtube.thumbnail_url == "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"
    assert metadata["title"] == "Fetched YouTube Title"


async def test_get_or_create_youtube_asset_uses_no_key_fallback_metadata(
    db_test,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(config.assets, "youtube_api_key", None)
    monkeypatch.setattr(config.assets, "youtube_metadata_fetcher", None)

    asset, metadata = await AssetCreateService().get_or_create_youtube_asset(
        db_test,
        video_url="https://youtu.be/Tvx-jhw2WJY?si=YF0_QCp59raNv_5b",
        source="video-domain",
    )

    assert asset.title == "YouTube Video: Tvx-jhw2WJY"
    assert asset.youtube.video_id == "Tvx-jhw2WJY"
    assert asset.youtube.youtube_url == "https://www.youtube.com/watch?v=Tvx-jhw2WJY"
    assert asset.youtube.channel_name == ""
    assert asset.youtube.duration_ms == 0
    assert asset.youtube.thumbnail_url == "https://img.youtube.com/vi/Tvx-jhw2WJY/maxresdefault.jpg"
    assert metadata["title"] == ""


async def test_get_or_create_youtube_asset_uses_prefetched_metadata_without_fetch(
    db_test,
    monkeypatch: pytest.MonkeyPatch,
):
    metadata = {
        "video_id": "dQw4w9WgXcQ",
        "youtube_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "title": "Fetched YouTube Title",
        "channel_name": "Fetched Channel",
        "duration_ms": 212000,
        "thumbnail_url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg",
    }
    fetch_mock = AsyncMock(return_value=metadata)
    monkeypatch.setattr(YoutubeStrategy, "fetch_metadata_async", fetch_mock)

    fetched_asset, _ = await AssetCreateService().get_or_create_youtube_asset(
        db_test,
        video_url="https://youtu.be/dQw4w9WgXcQ",
        source="video-domain",
    )
    expected = {
        "title": fetched_asset.title,
        "channel_name": fetched_asset.youtube.channel_name,
        "duration_ms": fetched_asset.youtube.duration_ms,
        "thumbnail_url": fetched_asset.youtube.thumbnail_url,
    }
    db_test.rollback()
    monkeypatch.setattr(
        YoutubeStrategy,
        "fetch_metadata_async",
        AsyncMock(side_effect=AssertionError("metadata fetch should be skipped")),
    )

    prefetched_asset, returned_metadata = await AssetCreateService().get_or_create_youtube_asset(
        db_test,
        video_url="https://youtu.be/dQw4w9WgXcQ",
        source="video-domain",
        metadata=metadata,
    )

    assert {
        "title": prefetched_asset.title,
        "channel_name": prefetched_asset.youtube.channel_name,
        "duration_ms": prefetched_asset.youtube.duration_ms,
        "thumbnail_url": prefetched_asset.youtube.thumbnail_url,
    } == expected
    assert returned_metadata == metadata
    fetch_mock.assert_awaited_once_with(
        youtube_url="https://youtu.be/dQw4w9WgXcQ",
        video_id=None,
    )


@pytest.mark.parametrize(
    ("metadata", "video_url", "video_id"),
    [
        ({}, "https://youtu.be/dQw4w9WgXcQ", None),
        ({"video_id": "invalid"}, "https://youtu.be/dQw4w9WgXcQ", None),
        ({"video_id": "Tvx-jhw2WJY"}, "https://youtu.be/dQw4w9WgXcQ", None),
        ({"video_id": "Tvx-jhw2WJY"}, None, "dQw4w9WgXcQ"),
    ],
)
async def test_get_or_create_youtube_asset_rejects_invalid_prefetched_metadata(
    db_test,
    metadata: dict[str, str],
    video_url: str | None,
    video_id: str | None,
):
    with pytest.raises(ValidationError):
        await AssetCreateService().get_or_create_youtube_asset(
            db_test,
            video_url=video_url,
            video_id=video_id,
            source="video-domain",
            metadata=metadata,
        )


async def test_get_or_create_youtube_asset_canonicalizes_prefetched_metadata_url(db_test):
    metadata = {"video_id": "dQw4w9WgXcQ", "title": "Prefetched Title"}

    asset, returned_metadata = await AssetCreateService().get_or_create_youtube_asset(
        db_test,
        video_url="https://youtu.be/dQw4w9WgXcQ",
        source="video-domain",
        metadata=metadata,
    )

    assert "youtube_url" not in metadata
    assert asset.youtube.youtube_url == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert returned_metadata["youtube_url"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


async def test_get_or_create_youtube_asset_reuses_existing_asset_with_prefetched_metadata(
    db_test,
    monkeypatch: pytest.MonkeyPatch,
):
    existing = _add_youtube_asset(db_test, video_id="dQw4w9WgXcQ")
    db_test.commit()
    fetch_mock = AsyncMock(side_effect=AssertionError("metadata fetch should be skipped"))
    monkeypatch.setattr(YoutubeStrategy, "fetch_metadata_async", fetch_mock)

    asset, returned_metadata = await AssetCreateService().get_or_create_youtube_asset(
        db_test,
        video_url="https://youtu.be/dQw4w9WgXcQ",
        source="second-domain",
        metadata={"video_id": "dQw4w9WgXcQ"},
    )

    assert asset.id == existing.id
    assert asset.title == "Existing Video"
    assert asset.source == "first-domain"
    assert returned_metadata["video_id"] == "dQw4w9WgXcQ"
    fetch_mock.assert_not_called()


async def test_get_or_create_youtube_asset_creates_when_only_deleted_duplicate_exists(
    db_test,
    monkeypatch: pytest.MonkeyPatch,
):
    _add_youtube_asset(db_test, video_id="dQw4w9WgXcQ", deleted=True)
    db_test.commit()
    monkeypatch.setattr(
        YoutubeStrategy,
        "fetch_metadata_async",
        AsyncMock(
            return_value={
                "video_id": "dQw4w9WgXcQ",
                "youtube_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                "title": "",
                "channel_name": "New Channel",
                "duration_ms": 2000,
                "thumbnail_url": "https://img.youtube.com/vi/dQw4w9WgXcQ/maxresdefault.jpg",
            }
        ),
    )

    asset, metadata = await AssetCreateService().get_or_create_youtube_asset(
        db_test,
        video_url="https://youtu.be/dQw4w9WgXcQ",
        source="new-domain",
        download_requested=True,
        download_mode=YoutubeDownloadMode.AUDIO_ONLY,
    )

    assert asset.id is not None
    assert asset.deleted_at is None
    assert asset.title == "YouTube Video: dQw4w9WgXcQ"
    assert asset.source == "new-domain"
    assert asset.youtube.channel_name == "New Channel"
    assert asset.youtube.download_requested is True
    assert asset.youtube.download_mode == YoutubeDownloadMode.AUDIO_ONLY
    assert metadata["video_id"] == "dQw4w9WgXcQ"


async def test_get_or_create_link_asset_reuses_active_asset_without_source_overwrite(
    db_test,
    monkeypatch: pytest.MonkeyPatch,
):
    existing = _add_link_asset(db_test, url="https://example.com/news?utm_source=x")
    db_test.commit()
    metadata_mock = AsyncMock()
    monkeypatch.setattr(LinkStrategy, "fetch_metadata_async", metadata_mock)

    asset, metadata = await AssetCreateService().get_or_create_link_asset(
        db_test,
        url="https://example.com/news",
        source="second-domain",
        title="Ignored Title",
    )

    assert asset.id == existing.id
    assert asset.source == "first-domain"
    assert metadata["site_name"] == "Existing Site"
    metadata_mock.assert_not_called()


async def test_get_or_create_link_asset_uses_fallback_metadata_when_fetch_fails(
    db_test,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(
        LinkStrategy,
        "fetch_metadata_async",
        AsyncMock(side_effect=RuntimeError("network failed")),
    )

    asset, metadata = await AssetCreateService().get_or_create_link_asset(
        db_test,
        url="https://example.com/article",
        source="news-domain",
        link_type="news",
        meta_extra={"source": "manual"},
        visibility=AssetVisibility.PUBLIC,
    )

    assert asset.title == "Link: example.com"
    assert asset.source == "news-domain"
    assert asset.meta == {"source": "manual"}
    assert asset.visibility == AssetVisibility.PUBLIC
    assert asset.link.url == "https://example.com/article"
    assert asset.link.site_name == ""
    assert metadata == {}


async def test_get_or_create_link_asset_uses_prefetched_metadata_without_fetch(
    db_test,
    monkeypatch: pytest.MonkeyPatch,
):
    metadata = {
        "title": "Fetched Link Title",
        "site_name": "Example Site",
        "description": "Fetched description",
    }
    fetch_mock = AsyncMock(return_value=metadata)
    monkeypatch.setattr(LinkStrategy, "fetch_metadata_async", fetch_mock)

    fetched_asset, _ = await AssetCreateService().get_or_create_link_asset(
        db_test,
        url="https://example.com/article",
        source="news-domain",
    )
    expected = {
        "title": fetched_asset.title,
        "site_name": fetched_asset.link.site_name,
        "description": fetched_asset.link.description,
    }
    db_test.rollback()
    monkeypatch.setattr(
        LinkStrategy,
        "fetch_metadata_async",
        AsyncMock(side_effect=AssertionError("metadata fetch should be skipped")),
    )

    prefetched_asset, returned_metadata = await AssetCreateService().get_or_create_link_asset(
        db_test,
        url="https://example.com/article",
        source="news-domain",
        metadata=metadata,
    )

    assert {
        "title": prefetched_asset.title,
        "site_name": prefetched_asset.link.site_name,
        "description": prefetched_asset.link.description,
    } == expected
    assert returned_metadata is metadata
    fetch_mock.assert_awaited_once_with(url="https://example.com/article")


async def test_get_or_create_link_asset_uses_empty_prefetched_metadata_fallback(
    db_test,
    monkeypatch: pytest.MonkeyPatch,
):
    fetch_mock = AsyncMock(side_effect=AssertionError("metadata fetch should be skipped"))
    monkeypatch.setattr(LinkStrategy, "fetch_metadata_async", fetch_mock)

    asset, metadata = await AssetCreateService().get_or_create_link_asset(
        db_test,
        url="https://example.com/article",
        source="news-domain",
        metadata={},
    )

    assert asset.title == "Link: example.com"
    assert asset.link.site_name == ""
    assert metadata == {}
    fetch_mock.assert_not_called()


async def test_get_or_create_link_asset_reuses_existing_asset_with_prefetched_metadata(
    db_test,
    monkeypatch: pytest.MonkeyPatch,
):
    existing = _add_link_asset(db_test, url="https://example.com/news")
    db_test.commit()
    fetch_mock = AsyncMock(side_effect=AssertionError("metadata fetch should be skipped"))
    monkeypatch.setattr(LinkStrategy, "fetch_metadata_async", fetch_mock)

    asset, returned_metadata = await AssetCreateService().get_or_create_link_asset(
        db_test,
        url="https://example.com/news",
        source="second-domain",
        metadata={},
    )

    assert asset.id == existing.id
    assert asset.title == "Existing Link"
    assert asset.source == "first-domain"
    assert returned_metadata["site_name"] == "Existing Site"
    fetch_mock.assert_not_called()


async def test_get_or_create_uploaded_image_asset_reuses_active_asset_without_upload(
    db_test,
    monkeypatch: pytest.MonkeyPatch,
):
    identity_type, identity_key = AssetIdentityService.build_file_identity_from_bytes(_MINIMAL_PNG)
    existing = AssetItemModel(
        title="Existing Image",
        type=AssetType.IMAGE,
        identity_type=identity_type,
        identity_key=identity_key,
        meta={},
        storage_path="assets/general/existing.png",
        size_bytes=len(_MINIMAL_PNG),
        note="",
        verification_status=AssetVerificationStatus.NOT_REQUIRED,
        visibility=AssetVisibility.PUBLIC,
        source="first-domain",
    )
    db_test.add(existing)
    db_test.flush()
    existing.image = AssetItemImageModel(asset_item_id=existing.id, width=2, height=3)
    db_test.add(existing.image)
    db_test.commit()
    upload_mock = AsyncMock()
    monkeypatch.setattr(
        "fast_domain.assets.services.asset_create_service.file_upload_service.commit_staged_upload",
        upload_mock,
    )

    asset = await AssetCreateService().get_or_create_uploaded_image_asset(
        db_test,
        file=UploadFile(filename="same.png", file=BytesIO(_MINIMAL_PNG)),
        upload_group="anime",
        source="second-domain",
    )

    assert asset.id == existing.id
    assert asset.source == "first-domain"
    assert asset.image.width == 2
    assert asset.image.height == 3
    upload_mock.assert_not_called()


async def test_get_or_create_uploaded_image_asset_creates_and_flushes(
    db_test,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(
        "fast_domain.assets.services.asset_create_service.file_upload_service.commit_staged_upload",
        AsyncMock(
            return_value={
                "file_path": "C:/tmp/uploads/assets/anime/poster.png",
                "relative_path": "assets/anime/poster.png",
                "file_size": len(_MINIMAL_PNG),
                "file_extension": ".png",
                "mime_type": "image/png",
            }
        ),
    )

    asset = await AssetCreateService().get_or_create_uploaded_image_asset(
        db_test,
        file=UploadFile(filename="poster.png", file=BytesIO(_MINIMAL_PNG)),
        upload_group="anime",
        source="ani_video",
        meta_extra={"source_url": "https://example.com/poster.png"},
        visibility=AssetVisibility.PUBLIC,
        width=2,
        height=3,
    )

    assert asset.id is not None
    assert asset.type == AssetType.IMAGE
    assert asset.title == "poster"
    assert asset.storage_path == "assets/anime/poster.png"
    assert asset.meta == {"source_url": "https://example.com/poster.png"}
    assert asset.visibility == AssetVisibility.PUBLIC
    assert asset.source == "ani_video"
    assert asset.image.width == 2
    assert asset.image.height == 3


async def test_get_or_create_uploaded_image_asset_rejects_deleted_duplicate(db_test):
    identity_type, identity_key = AssetIdentityService.build_file_identity_from_bytes(_MINIMAL_PNG)
    deleted = AssetItemModel(
        title="Deleted Image",
        type=AssetType.IMAGE,
        identity_type=identity_type,
        identity_key=identity_key,
        meta={},
        storage_path="assets/general/deleted.png",
        size_bytes=len(_MINIMAL_PNG),
        note="",
        verification_status=AssetVerificationStatus.NOT_REQUIRED,
        visibility=AssetVisibility.AUTHENTICATED,
        source="first-domain",
        deleted_at=datetime.now(timezone.utc),
    )
    db_test.add(deleted)
    db_test.commit()

    with pytest.raises(DuplicateResourceError):
        await AssetCreateService().get_or_create_uploaded_image_asset(
            db_test,
            file=UploadFile(filename="same.png", file=BytesIO(_MINIMAL_PNG)),
            upload_group="anime",
            source="second-domain",
        )


async def test_get_or_create_uploaded_video_asset_creates_video_detail(
    db_test,
    monkeypatch: pytest.MonkeyPatch,
):
    content = b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00isommp42"
    monkeypatch.setattr(
        "fast_domain.assets.services.asset_create_service.file_upload_service.commit_staged_upload",
        AsyncMock(
            return_value={
                "file_path": "C:/tmp/uploads/assets/anime/clip.mp4",
                "relative_path": "assets/anime/clip.mp4",
                "file_size": len(content),
                "file_extension": ".mp4",
                "mime_type": "video/mp4",
            }
        ),
    )

    asset = await AssetCreateService().get_or_create_uploaded_video_asset(
        db_test,
        file=UploadFile(filename="clip.mp4", file=BytesIO(content)),
        upload_group="anime",
        source="ani_video",
        title="Clip",
        width=1920,
        height=1080,
        fps=30,
        duration_ms=1234,
        codec="h264",
    )

    assert asset.type == AssetType.VIDEO
    assert asset.title == "Clip"
    assert asset.verification_status == AssetVerificationStatus.PENDING
    assert isinstance(asset.video, AssetItemVideoModel)
    assert asset.video.width == 1920
    assert asset.video.height == 1080
    assert asset.video.fps == 30
    assert asset.video.duration_ms == 1234
    assert asset.video.codec == "h264"
