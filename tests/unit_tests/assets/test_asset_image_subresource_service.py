from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from fast_domain.assets.models.asset_item import AssetType
from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    ThumbnailSyncStatus,
)
from fast_domain.assets.services.asset_image_subresource_service import (
    AssetImageSubresourceService,
)
from fast_domain.exceptions import ResourceNotFoundError, ValidationError
from tests.fixtures.assets import make_test_asset_item

pytestmark = pytest.mark.anyio


def _build_service(*, asset=None):
    session = Mock()
    session.commit = AsyncMock()
    service = AssetImageSubresourceService(session=session)
    service.asset_item_service = Mock(
        get_asset_by_id=AsyncMock(side_effect=[asset, asset])
    )
    return service, session


def _make_youtube_asset(**youtube_overrides) -> tuple:
    asset = make_test_asset_item(
        id=1, type=AssetType.YOUTUBE, storage_path="", size_bytes=0, note="", meta={}
    )
    youtube_defaults = dict(
        id=30,
        asset_item_id=1,
        video_id="abc123xyz00",
        youtube_url="https://www.youtube.com/watch?v=abc123xyz00",
        thumbnail_sync_status=ThumbnailSyncStatus.NONE,
    )
    youtube_defaults.update(youtube_overrides)
    asset.youtube = AssetItemYoutubeModel(**youtube_defaults)
    return asset, asset.youtube


_SUBRESOURCE_KWARGS = dict(
    expected_type=AssetType.YOUTUBE,
    detail_attr="youtube",
    not_found_detail="YouTube asset not found",
    storage_path_attr="thumbnail_storage_path",
    status_attr="thumbnail_sync_status",
    synced_at_attr="thumbnail_synced_at",
)


async def test_delete_image_subresource_raises_not_found_when_asset_missing():
    service, _session = _build_service(asset=None)

    with pytest.raises(ResourceNotFoundError):
        await service.delete_image_subresource(
            item_id=1,
            none_status_value=ThumbnailSyncStatus.NONE,
            **_SUBRESOURCE_KWARGS,
        )


async def test_delete_image_subresource_clears_fields_and_deletes_file(monkeypatch):
    asset, youtube = _make_youtube_asset(
        thumbnail_storage_path="assets/youtube/old_thumb.jpg",
        thumbnail_sync_status=ThumbnailSyncStatus.MANUAL,
    )
    service, session = _build_service(asset=asset)
    deleted_paths = []
    monkeypatch.setattr(
        "fast_domain.assets.services.asset_image_subresource_service"
        ".file_upload_service.delete_file",
        lambda path: deleted_paths.append(path),
    )

    result = await service.delete_image_subresource(
        item_id=1,
        none_status_value=ThumbnailSyncStatus.NONE,
        **_SUBRESOURCE_KWARGS,
    )

    assert deleted_paths == ["assets/youtube/old_thumb.jpg"]
    assert youtube.thumbnail_storage_path is None
    assert youtube.thumbnail_sync_status == ThumbnailSyncStatus.NONE
    assert youtube.thumbnail_synced_at is None
    session.commit.assert_awaited_once()
    assert result["id"] == 1


async def test_upload_image_subresource_raises_not_found_when_asset_missing():
    service, _session = _build_service(asset=None)

    with pytest.raises(ResourceNotFoundError):
        await service.upload_image_subresource(
            item_id=1,
            file=Mock(),
            manual_status_value=ThumbnailSyncStatus.MANUAL,
            allowed_formats=["JPEG"],
            max_size=1000,
            group="youtube",
            filename_factory=lambda youtube, ext: f"yt_thumb_{youtube.video_id}{ext}",
            default_ext=".jpg",
            **_SUBRESOURCE_KWARGS,
        )


def _patch_upload_pipeline(monkeypatch, *, validate_result=None, validate_error=None):
    module = "fast_domain.assets.services.asset_image_subresource_service"
    staged = SimpleNamespace(path="staged/path")
    monkeypatch.setattr(
        f"{module}.file_upload_service.stage_upload", AsyncMock(return_value=staged)
    )
    monkeypatch.setattr(
        f"{module}.file_upload_service.commit_staged_upload",
        AsyncMock(
            return_value={
                "relative_path": "assets/youtube/new_thumb.jpg",
                "file_path": "/abs/assets/youtube/new_thumb.jpg",
            }
        ),
    )
    monkeypatch.setattr(
        f"{module}.file_upload_service.discard_staged_upload", AsyncMock()
    )
    deleted_paths = []
    monkeypatch.setattr(
        f"{module}.file_upload_service.delete_file",
        lambda path: deleted_paths.append(path),
    )
    if validate_error is not None:

        def _raise(*_args, **_kwargs):
            raise validate_error

        monkeypatch.setattr(f"{module}.validate_image_path", _raise)
    else:
        monkeypatch.setattr(
            f"{module}.validate_image_path", lambda *_args, **_kwargs: validate_result
        )
    return deleted_paths


async def test_upload_image_subresource_updates_fields_and_commits(monkeypatch):
    asset, youtube = _make_youtube_asset(
        thumbnail_storage_path="assets/youtube/old_thumb.jpg",
    )
    service, session = _build_service(asset=asset)
    deleted_paths = _patch_upload_pipeline(
        monkeypatch, validate_result=("JPEG", (10, 10))
    )

    result = await service.upload_image_subresource(
        item_id=1,
        file=Mock(),
        manual_status_value=ThumbnailSyncStatus.MANUAL,
        allowed_formats=["JPEG"],
        max_size=1000,
        group="youtube",
        filename_factory=lambda yt, ext: f"yt_thumb_{yt.video_id}{ext}",
        default_ext=".jpg",
        **_SUBRESOURCE_KWARGS,
    )

    assert youtube.thumbnail_storage_path == "assets/youtube/new_thumb.jpg"
    assert youtube.thumbnail_sync_status == ThumbnailSyncStatus.MANUAL
    assert youtube.thumbnail_synced_at is not None
    session.commit.assert_awaited_once()
    assert deleted_paths == ["assets/youtube/old_thumb.jpg"]
    assert result["id"] == 1


async def test_upload_image_subresource_propagates_validation_error(monkeypatch):
    asset, youtube = _make_youtube_asset()
    service, session = _build_service(asset=asset)
    _patch_upload_pipeline(
        monkeypatch, validate_error=ValidationError("Invalid image file")
    )

    with pytest.raises(ValidationError):
        await service.upload_image_subresource(
            item_id=1,
            file=Mock(),
            manual_status_value=ThumbnailSyncStatus.MANUAL,
            allowed_formats=["JPEG"],
            max_size=1000,
            group="youtube",
            filename_factory=lambda yt, ext: f"yt_thumb_{yt.video_id}{ext}",
            default_ext=".jpg",
            **_SUBRESOURCE_KWARGS,
        )

    session.commit.assert_not_awaited()
    assert youtube.thumbnail_storage_path is None
