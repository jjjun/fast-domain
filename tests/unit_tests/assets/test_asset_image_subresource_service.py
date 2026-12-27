import dataclasses
import mimetypes
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from fast_domain.assets.config import AssetConfig
from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_link import ScreenshotSyncStatus
from fast_domain.assets.models.asset_item_youtube import ThumbnailSyncStatus
from fast_domain.assets.services.asset_image_subresource_service import (
    LINK_SCREENSHOT,
    YOUTUBE_THUMBNAIL,
    AssetImageSubresourceService,
    ImageSubresourceSpec,
)
from fast_domain.config import config as fast_domain_config
from fast_domain.exceptions import ResourceNotFoundError, ValidationError
from tests.fixtures.assets import (
    make_asset_with_link,
    make_asset_with_youtube,
    make_test_asset_item,
)

_MODULE = "fast_domain.assets.services.asset_image_subresource_service"

_SPECS = [
    pytest.param(YOUTUBE_THUMBNAIL, id="thumbnail"),
    pytest.param(LINK_SCREENSHOT, id="screenshot"),
]


def _build_service(*, asset=None):
    session = Mock()
    session.commit = AsyncMock()
    service = AssetImageSubresourceService(session=session)
    service.asset_item_service = Mock(
        get_asset_by_id=AsyncMock(side_effect=[asset, asset])
    )
    return service, session


def _make_asset_and_youtube(**youtube_overrides):
    asset = make_asset_with_youtube(
        youtube_kwargs=youtube_overrides,
        youtube_id=30,
    )
    return asset, asset.youtube


def _make_asset_and_detail(spec: ImageSubresourceSpec, **detail_overrides):
    """Build the asset type that ``spec`` describes, with its detail row."""
    if spec is YOUTUBE_THUMBNAIL:
        return _make_asset_and_youtube(**detail_overrides)
    asset = make_asset_with_link(link_kwargs=detail_overrides)
    return asset, asset.link


def _spec_values(spec: ImageSubresourceSpec) -> dict:
    return {
        field.name: getattr(spec, field.name)
        for field in dataclasses.fields(spec)
        if field.name != "filename_factory"
    }


def test_each_subresource_is_described_by_its_own_values():
    assert _spec_values(YOUTUBE_THUMBNAIL) == {
        "expected_type": AssetType.YOUTUBE,
        "detail_attr": "youtube",
        "not_found_detail": "YouTube asset not found",
        "media_not_found_detail": "Thumbnail not found",
        "storage_path_attr": "thumbnail_storage_path",
        "status_attr": "thumbnail_sync_status",
        "synced_at_attr": "thumbnail_synced_at",
        "manual_status_value": ThumbnailSyncStatus.MANUAL,
        "none_status_value": ThumbnailSyncStatus.NONE,
        "allowed_formats_setting": "thumbnail_allowed_formats",
        "max_size_setting": "thumbnail_max_size_bytes",
        "group": "youtube",
    }
    assert _spec_values(LINK_SCREENSHOT) == {
        "expected_type": AssetType.LINK,
        "detail_attr": "link",
        "not_found_detail": "Link asset not found",
        "media_not_found_detail": "Screenshot not found",
        "storage_path_attr": "screenshot_storage_path",
        "status_attr": "screenshot_sync_status",
        "synced_at_attr": "screenshot_synced_at",
        "manual_status_value": ScreenshotSyncStatus.MANUAL,
        "none_status_value": ScreenshotSyncStatus.NONE,
        "allowed_formats_setting": "screenshot_allowed_formats",
        "max_size_setting": "screenshot_max_size_bytes",
        "group": "link",
    }
    # The two status enums are string enums, so a member of one compares equal
    # to the member of the other with the same value. Identity tells them apart.
    assert YOUTUBE_THUMBNAIL.manual_status_value is ThumbnailSyncStatus.MANUAL
    assert YOUTUBE_THUMBNAIL.none_status_value is ThumbnailSyncStatus.NONE
    assert LINK_SCREENSHOT.manual_status_value is ScreenshotSyncStatus.MANUAL
    assert LINK_SCREENSHOT.none_status_value is ScreenshotSyncStatus.NONE


@pytest.mark.parametrize("spec", _SPECS)
def test_spec_names_columns_and_settings_that_exist(spec):
    detail_model = getattr(AssetItemModel, spec.detail_attr).property.mapper.class_
    setting_names = {field.name for field in dataclasses.fields(AssetConfig)}

    assert {
        spec.storage_path_attr,
        spec.status_attr,
        spec.synced_at_attr,
    } <= set(detail_model.__table__.columns.keys())
    assert {spec.allowed_formats_setting, spec.max_size_setting} <= setting_names


@pytest.mark.parametrize("spec", _SPECS)
def test_spec_cannot_be_changed_after_it_is_built(spec):
    with pytest.raises(dataclasses.FrozenInstanceError):
        spec.group = "elsewhere"


@pytest.mark.parametrize("spec", _SPECS)
def test_spec_reads_the_upload_limits_from_the_configuration_on_every_call(
    monkeypatch, spec
):
    assets_config = fast_domain_config.assets
    first_formats = ["GIF"]
    second_formats = ["AVIF", "PNG"]

    monkeypatch.setattr(assets_config, spec.allowed_formats_setting, first_formats)
    monkeypatch.setattr(assets_config, spec.max_size_setting, 11)
    assert spec.allowed_formats() is first_formats
    assert spec.max_size() == 11

    monkeypatch.setattr(assets_config, spec.allowed_formats_setting, second_formats)
    monkeypatch.setattr(assets_config, spec.max_size_setting, 22)
    assert spec.allowed_formats() is second_formats
    assert spec.max_size() == 22


@pytest.mark.parametrize("spec", _SPECS)
def test_spec_reads_the_upload_limits_from_a_replaced_assets_configuration(
    monkeypatch, spec
):
    replaced = dataclasses.replace(
        fast_domain_config.assets,
        **{spec.allowed_formats_setting: ["GIF"], spec.max_size_setting: 33},
    )

    monkeypatch.setattr(fast_domain_config, "assets", replaced)

    assert spec.allowed_formats() == ["GIF"]
    assert spec.max_size() == 33


def test_stored_file_names_carry_the_owner_and_a_fresh_random_part():
    youtube = SimpleNamespace(video_id="dQw4w9WgXcQ")
    link = SimpleNamespace(asset_item_id=99)

    thumbnail_names = [
        YOUTUBE_THUMBNAIL.filename_factory(7, youtube, ".jpg") for _ in range(2)
    ]
    screenshot_names = [
        LINK_SCREENSHOT.filename_factory(7, link, ".png") for _ in range(2)
    ]

    for name in thumbnail_names:
        assert re.fullmatch(r"yt_thumb_dQw4w9WgXcQ_[0-9a-f]{32}\.jpg", name)
    # The screenshot is named after the asset id of the request.
    for name in screenshot_names:
        assert re.fullmatch(r"link_screenshot_7_[0-9a-f]{32}\.png", name)
    assert thumbnail_names[0] != thumbnail_names[1]
    assert screenshot_names[0] != screenshot_names[1]


@pytest.mark.parametrize("spec", _SPECS)
async def test_delete_image_subresource_raises_not_found_when_asset_missing(spec):
    service, _session = _build_service(asset=None)

    with pytest.raises(ResourceNotFoundError, match=f"^{spec.not_found_detail}$"):
        await service.delete_image_subresource(item_id=1, spec=spec)


@pytest.mark.parametrize("spec", _SPECS)
async def test_upload_image_subresource_raises_not_found_when_asset_missing(spec):
    service, _session = _build_service(asset=None)

    with pytest.raises(ResourceNotFoundError, match=f"^{spec.not_found_detail}$"):
        await service.upload_image_subresource(item_id=1, file=Mock(), spec=spec)


@pytest.mark.parametrize("spec", _SPECS)
@pytest.mark.parametrize("case", ["another-type", "no-detail-row"])
async def test_asset_without_the_subresource_is_not_found(monkeypatch, spec, case):
    if case == "another-type":
        other_spec = LINK_SCREENSHOT if spec is YOUTUBE_THUMBNAIL else YOUTUBE_THUMBNAIL
        asset, _detail = _make_asset_and_detail(other_spec)
    else:
        asset = make_test_asset_item(
            id=1, type=spec.expected_type, storage_path="", size_bytes=0, note="", meta={}
        )
    service, session = _build_service(asset=asset)
    stage_upload = AsyncMock()
    monkeypatch.setattr(f"{_MODULE}.file_upload_service.stage_upload", stage_upload)

    with pytest.raises(ResourceNotFoundError, match=f"^{spec.not_found_detail}$"):
        await service.upload_image_subresource(item_id=1, file=Mock(), spec=spec)
    with pytest.raises(ResourceNotFoundError, match=f"^{spec.not_found_detail}$"):
        await service.delete_image_subresource(item_id=1, spec=spec)

    stage_upload.assert_not_awaited()
    session.commit.assert_not_awaited()


async def test_delete_image_subresource_clears_fields_and_deletes_file(monkeypatch):
    asset, youtube = _make_asset_and_youtube(
        thumbnail_storage_path="assets/youtube/old_thumb.jpg",
        thumbnail_sync_status=ThumbnailSyncStatus.MANUAL,
    )
    service, session = _build_service(asset=asset)
    deleted_paths = []
    monkeypatch.setattr(
        f"{_MODULE}.file_upload_service.delete_file",
        lambda path: deleted_paths.append(path),
    )

    result = await service.delete_image_subresource(item_id=1, spec=YOUTUBE_THUMBNAIL)

    assert deleted_paths == ["assets/youtube/old_thumb.jpg"]
    assert youtube.thumbnail_storage_path is None
    assert youtube.thumbnail_sync_status == ThumbnailSyncStatus.NONE
    assert youtube.thumbnail_synced_at is None
    session.commit.assert_awaited_once()
    assert result["id"] == 1


def _patch_upload_pipeline(monkeypatch, *, validate_result=None, validate_error=None):
    staged = SimpleNamespace(path="staged/path")
    monkeypatch.setattr(
        f"{_MODULE}.file_upload_service.stage_upload", AsyncMock(return_value=staged)
    )
    monkeypatch.setattr(
        f"{_MODULE}.file_upload_service.commit_staged_upload",
        AsyncMock(
            return_value={
                "relative_path": "assets/youtube/new_thumb.jpg",
                "file_path": "/abs/assets/youtube/new_thumb.jpg",
            }
        ),
    )
    monkeypatch.setattr(
        f"{_MODULE}.file_upload_service.discard_staged_upload", AsyncMock()
    )
    deleted_paths = []
    monkeypatch.setattr(
        f"{_MODULE}.file_upload_service.delete_file",
        lambda path: deleted_paths.append(path),
    )
    if validate_error is not None:

        def _raise(*_args, **_kwargs):
            raise validate_error

        monkeypatch.setattr(f"{_MODULE}.validate_image_path", _raise)
    else:
        monkeypatch.setattr(
            f"{_MODULE}.validate_image_path", lambda *_args, **_kwargs: validate_result
        )
    return deleted_paths


async def test_upload_image_subresource_updates_fields_and_commits(monkeypatch):
    asset, youtube = _make_asset_and_youtube(
        thumbnail_storage_path="assets/youtube/old_thumb.jpg",
    )
    service, session = _build_service(asset=asset)
    deleted_paths = _patch_upload_pipeline(
        monkeypatch, validate_result=("JPEG", (10, 10))
    )

    result = await service.upload_image_subresource(
        item_id=1, file=Mock(), spec=YOUTUBE_THUMBNAIL
    )

    assert youtube.thumbnail_storage_path == "assets/youtube/new_thumb.jpg"
    assert youtube.thumbnail_sync_status == ThumbnailSyncStatus.MANUAL
    assert youtube.thumbnail_synced_at is not None
    session.commit.assert_awaited_once()
    assert deleted_paths == ["assets/youtube/old_thumb.jpg"]
    assert result["id"] == 1


async def test_upload_image_subresource_does_not_delete_stored_file_when_paths_match(
    monkeypatch,
):
    path = "assets/youtube/yt_thumb_dQw4w9WgXcQ.jpg"
    asset, youtube = _make_asset_and_youtube(thumbnail_storage_path=path)
    service, session = _build_service(asset=asset)
    _patch_upload_pipeline(monkeypatch, validate_result=("JPEG", (10, 10)))
    commit_upload = AsyncMock(
        return_value={"relative_path": path, "file_path": f"/uploads/{path}"}
    )
    monkeypatch.setattr(
        f"{_MODULE}.file_upload_service.commit_staged_upload",
        commit_upload,
    )
    delete_file = Mock()
    monkeypatch.setattr(
        f"{_MODULE}.file_upload_service.delete_file",
        delete_file,
    )

    await service.upload_image_subresource(
        item_id=1, file=Mock(), spec=YOUTUBE_THUMBNAIL
    )

    assert youtube.thumbnail_storage_path == path
    session.commit.assert_awaited_once()
    delete_file.assert_not_called()


@pytest.mark.parametrize("spec", _SPECS)
@pytest.mark.parametrize(
    ("image_format", "expected_extension", "expected_content_type"),
    [
        ("GIF", ".gif", "image/gif"),
        ("AVIF", ".avif", "image/avif"),
    ],
)
async def test_upload_image_subresource_uses_canonical_format_metadata(
    monkeypatch,
    spec,
    image_format,
    expected_extension,
    expected_content_type,
):
    asset, _detail = _make_asset_and_detail(spec)
    service, _session = _build_service(asset=asset)
    _patch_upload_pipeline(monkeypatch, validate_result=(image_format, (10, 10)))
    commit_upload = AsyncMock(
        return_value={
            "relative_path": f"assets/{spec.group}/stored{expected_extension}",
            "file_path": f"/uploads/assets/{spec.group}/stored{expected_extension}",
        }
    )
    monkeypatch.setattr(
        f"{_MODULE}.file_upload_service.commit_staged_upload",
        commit_upload,
    )

    await service.upload_image_subresource(item_id=1, file=Mock(), spec=spec)

    filename = commit_upload.await_args.kwargs["filename"]
    assert filename.endswith(expected_extension)
    assert mimetypes.guess_type(filename)[0] == expected_content_type


@pytest.mark.parametrize("spec", _SPECS)
async def test_upload_uses_the_limits_that_are_configured_when_it_runs(
    monkeypatch, spec
):
    assets_config = fast_domain_config.assets
    validated_with = []
    stage_upload = AsyncMock(return_value=SimpleNamespace(path="staged/path"))

    def validate(_path, *, allowed_formats):
        validated_with.append(allowed_formats)
        return ("PNG", (10, 10))

    for formats, max_size in ((["PNG"], 111), (["PNG", "GIF"], 222)):
        asset, _detail = _make_asset_and_detail(spec)
        service, _session = _build_service(asset=asset)
        _patch_upload_pipeline(monkeypatch)
        monkeypatch.setattr(f"{_MODULE}.file_upload_service.stage_upload", stage_upload)
        monkeypatch.setattr(f"{_MODULE}.validate_image_path", validate)
        monkeypatch.setattr(assets_config, spec.allowed_formats_setting, formats)
        monkeypatch.setattr(assets_config, spec.max_size_setting, max_size)

        await service.upload_image_subresource(item_id=1, file=Mock(), spec=spec)

        assert validated_with[-1] is formats
        assert stage_upload.await_args.kwargs == {
            "upload_kind": "asset",
            "group": spec.group,
            "max_size": max_size,
        }


@pytest.mark.parametrize("spec", _SPECS)
async def test_upload_keeps_the_limits_that_were_configured_when_it_started(
    monkeypatch, spec
):
    assets_config = fast_domain_config.assets
    asset, _detail = _make_asset_and_detail(spec)
    service, _session = _build_service(asset=asset)
    _patch_upload_pipeline(monkeypatch)
    stage_upload = AsyncMock(return_value=SimpleNamespace(path="staged/path"))
    validated_with = []

    def validate(_path, *, allowed_formats):
        validated_with.append(allowed_formats)
        return ("PNG", (10, 10))

    monkeypatch.setattr(f"{_MODULE}.file_upload_service.stage_upload", stage_upload)
    monkeypatch.setattr(f"{_MODULE}.validate_image_path", validate)
    formats_at_start = ["PNG"]
    monkeypatch.setattr(assets_config, spec.allowed_formats_setting, formats_at_start)
    monkeypatch.setattr(assets_config, spec.max_size_setting, 111)

    async def look_up_while_the_settings_change(*_args, **_kwargs):
        monkeypatch.setattr(assets_config, spec.allowed_formats_setting, ["GIF"])
        monkeypatch.setattr(assets_config, spec.max_size_setting, 222)
        return asset

    service.asset_item_service.get_asset_by_id = AsyncMock(
        side_effect=look_up_while_the_settings_change
    )

    await service.upload_image_subresource(item_id=1, file=Mock(), spec=spec)

    assert len(validated_with) == 1
    assert validated_with[0] is formats_at_start
    assert stage_upload.await_args.kwargs["max_size"] == 111


async def test_upload_image_subresource_propagates_validation_error(monkeypatch):
    asset, youtube = _make_asset_and_youtube()
    service, session = _build_service(asset=asset)
    _patch_upload_pipeline(
        monkeypatch, validate_error=ValidationError("Invalid image file")
    )

    with pytest.raises(ValidationError):
        await service.upload_image_subresource(
            item_id=1, file=Mock(), spec=YOUTUBE_THUMBNAIL
        )

    session.commit.assert_not_awaited()
    assert youtube.thumbnail_storage_path is None
