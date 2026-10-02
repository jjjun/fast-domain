from collections.abc import Mapping
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from fast_domain.assets.models.asset_item import (
    AssetItemModel,
    AssetType,
    AssetVisibility,
)
from fast_domain.assets.models.asset_item_link import (
    AssetItemLinkModel,
    ScreenshotSyncStatus,
    SiteCheckStatus,
)
from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    ThumbnailSyncStatus,
    YoutubeDownloadMode,
    YoutubeDownloadStatus,
)


def make_test_asset_item(**kwargs) -> AssetItemModel:
    identity_type = kwargs.pop("identity_type", "test_asset_id")
    identity_key = kwargs.pop("identity_key", f"test:{uuid4().hex}")
    visibility = kwargs.pop("visibility", AssetVisibility.AUTHENTICATED)
    source = kwargs.pop("source", "")
    return AssetItemModel(
        identity_type=identity_type,
        identity_key=identity_key,
        visibility=visibility,
        source=source,
        **kwargs,
    )


def make_youtube(**overrides) -> AssetItemYoutubeModel:
    video_id = overrides.get("video_id", "abc123xyz00")
    defaults = {
        "asset_item_id": 1,
        "video_id": video_id,
        "youtube_url": f"https://www.youtube.com/watch?v={video_id}",
        "download_status": YoutubeDownloadStatus.NONE,
    }
    defaults.update(overrides)
    return AssetItemYoutubeModel(**defaults)


def make_link_model(**overrides) -> AssetItemLinkModel:
    defaults = {
        "id": 1,
        "asset_item_id": 1,
        "url": "https://example.com",
        "link_type": "other",
        "site_name": "",
        "description": "",
        "site_check_status": SiteCheckStatus.UNKNOWN,
        "site_checked_at": None,
        "site_check_http_status": None,
        "screenshot_storage_path": None,
        "screenshot_synced_at": None,
        "screenshot_sync_status": ScreenshotSyncStatus.NONE,
    }
    defaults.update(overrides)
    return AssetItemLinkModel(**defaults)


def make_asset_with_link(link_kwargs=None, *, asset_id: int = 1) -> AssetItemModel:
    asset = make_test_asset_item(
        id=asset_id,
        title="Test Link",
        type=AssetType.LINK,
        storage_path="",
        size_bytes=0,
        note="",
        meta={},
    )
    link = make_link_model(**(link_kwargs or {}))
    asset.link = link
    return asset


def make_youtube_asset(**youtube_kwargs) -> AssetItemYoutubeModel:
    defaults = {
        "id": 1,
        "asset_item_id": 1,
        "video_id": "dQw4w9WgXcQ",
        "youtube_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "channel_name": "Test Channel",
        "duration_ms": 120000,
        "thumbnail_url": "https://img.youtube.com/vi/dQw4w9WgXcQ/maxresdefault.jpg",
        "thumbnail_storage_path": None,
        "thumbnail_synced_at": None,
        "thumbnail_sync_status": ThumbnailSyncStatus.NONE,
    }
    defaults.update(youtube_kwargs)
    return AssetItemYoutubeModel(**defaults)


def make_asset_with_youtube(
    youtube_kwargs=None,
    *,
    asset_id: int = 1,
    youtube_id: int | None = None,
) -> AssetItemModel:
    asset = make_test_asset_item(
        id=asset_id,
        title="Test YouTube",
        type=AssetType.YOUTUBE,
        storage_path="",
        size_bytes=0,
        note="",
        meta={},
    )
    youtube_kwargs = dict(youtube_kwargs or {})
    youtube_kwargs.setdefault("asset_item_id", asset_id)
    if youtube_id is not None:
        youtube_kwargs.setdefault("id", youtube_id)
    asset.youtube = make_youtube_asset(**youtube_kwargs)
    return asset


async def persist_youtube_asset(
    session: Session | AsyncSession,
    *,
    title: str = "Test YouTube asset",
    video_id: str | None = None,
    download_requested: bool | None = None,
    download_mode: YoutubeDownloadMode | None = None,
    download_status: YoutubeDownloadStatus | None = None,
    asset_fields: Mapping[str, object] | None = None,
    youtube_fields: Mapping[str, object] | None = None,
    commit: bool = False,
) -> AssetItemYoutubeModel:
    video_id = video_id or f"test-{uuid4().hex[:7]}"
    asset_values = {
        "type": AssetType.YOUTUBE,
        "identity_type": "youtube_video_id",
        "identity_key": video_id,
        "storage_path": "",
        "size_bytes": 0,
        "note": "",
        "meta": {},
    }
    asset_values.update(asset_fields or {})
    asset = make_test_asset_item(title=title, **asset_values)
    session.add(asset)
    if isinstance(session, AsyncSession):
        await session.flush()
    else:
        session.flush()

    youtube_values = {
        "video_id": video_id,
        "youtube_url": f"https://www.youtube.com/watch?v={video_id}",
        "channel_name": "Test Channel",
        "duration_ms": 1000,
        "thumbnail_url": f"https://img.youtube.com/vi/{video_id}/hqdefault.jpg",
    }
    if download_requested is not None:
        youtube_values["download_requested"] = download_requested
    if download_mode is not None:
        youtube_values["download_mode"] = download_mode
    if download_status is not None:
        youtube_values["download_status"] = download_status
    youtube_values.update(youtube_fields or {})
    youtube = AssetItemYoutubeModel(asset_item_id=asset.id, **youtube_values)
    asset.youtube = youtube
    session.add(youtube)
    if isinstance(session, AsyncSession):
        await session.flush()
        if commit:
            await session.commit()
    else:
        session.flush()
        if commit:
            session.commit()
    return youtube


async def persist_link_asset(
    session: Session | AsyncSession,
    *,
    title: str = "Test link asset",
    url: str | None = None,
    asset_fields: Mapping[str, object] | None = None,
    link_fields: Mapping[str, object] | None = None,
    commit: bool = False,
) -> AssetItemLinkModel:
    url = url or f"https://example.com/{uuid4().hex}"
    asset_values = {
        "type": AssetType.LINK,
        "identity_type": "url",
        "identity_key": url,
        "storage_path": "",
        "size_bytes": 0,
        "note": "",
        "meta": {},
    }
    asset_values.update(asset_fields or {})
    asset = make_test_asset_item(title=title, **asset_values)
    session.add(asset)
    if isinstance(session, AsyncSession):
        await session.flush()
    else:
        session.flush()

    link_values = {"url": url, "link_type": "other"}
    link_values.update(link_fields or {})
    link = AssetItemLinkModel(asset_item_id=asset.id, **link_values)
    asset.link = link
    session.add(link)
    if isinstance(session, AsyncSession):
        await session.flush()
        if commit:
            await session.commit()
    else:
        session.flush()
        if commit:
            session.commit()
    return link
