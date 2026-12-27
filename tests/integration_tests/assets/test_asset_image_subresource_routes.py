"""Upload and delete routes of the two image subresources of an asset.

A YouTube asset has a thumbnail and a link asset has a screenshot. Both are
uploaded and deleted by an admin through a pair of routes that work the same
way, so every test here runs once for each of them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from pathlib import Path

import pytest
from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient

from fast_domain.assets.models.asset_item import AssetType
from fast_domain.assets.models.asset_item_link import ScreenshotSyncStatus
from fast_domain.assets.models.asset_item_youtube import ThumbnailSyncStatus
from fast_domain.assets.repositories.asset_item import AssetItemRepository
from fast_domain.assets.serializers import serialize_asset_item
from fast_domain.assets.services.asset_item_service import AssetItemService
from fast_domain.assets.services.image_validation import validate_image_path
from fast_domain.config import config as fast_domain_config
from fast_domain.files import file_upload_service
from fast_domain.testing import authenticated_request, create_test_user_with_role
from tests.fixtures.assets import (
    make_test_asset_item,
    persist_link_asset,
    persist_youtube_asset,
)
from tests.fixtures.images import image_bytes


@dataclass(frozen=True)
class _Subresource:
    """What a test needs to know about one image subresource."""

    name: str
    route: str
    owner_type: AssetType
    asset_not_found: str
    path_column: str
    status_column: str
    synced_at_column: str
    manual_status: Enum
    none_status: Enum
    synced_status: Enum
    formats_setting: str
    max_size_setting: str
    default_formats: tuple[str, ...]
    default_max_size: int
    refused_format: str
    refused_extension: str
    refused_content_type: str
    directory: str
    group: str
    content_url_field: str
    status_field: str

    def url(self, item_id: object) -> str:
        return self.route.format(item_id=item_id)


_THUMBNAIL = _Subresource(
    name="thumbnail",
    route="/assets/youtubes/{item_id}/thumbnail",
    owner_type=AssetType.YOUTUBE,
    asset_not_found="YouTube asset not found",
    path_column="thumbnail_storage_path",
    status_column="thumbnail_sync_status",
    synced_at_column="thumbnail_synced_at",
    manual_status=ThumbnailSyncStatus.MANUAL,
    none_status=ThumbnailSyncStatus.NONE,
    synced_status=ThumbnailSyncStatus.SYNCED,
    formats_setting="thumbnail_allowed_formats",
    max_size_setting="thumbnail_max_size_bytes",
    default_formats=("JPEG", "PNG", "WEBP"),
    default_max_size=5 * 1024 * 1024,
    refused_format="GIF",
    refused_extension=".gif",
    refused_content_type="image/gif",
    directory="assets/youtube",
    group="youtube",
    content_url_field="thumbnail_content_url",
    status_field="thumbnail_sync_status",
)

_SCREENSHOT = _Subresource(
    name="screenshot",
    route="/assets/links/{item_id}/screenshot",
    owner_type=AssetType.LINK,
    asset_not_found="Link asset not found",
    path_column="screenshot_storage_path",
    status_column="screenshot_sync_status",
    synced_at_column="screenshot_synced_at",
    manual_status=ScreenshotSyncStatus.MANUAL,
    none_status=ScreenshotSyncStatus.NONE,
    synced_status=ScreenshotSyncStatus.SYNCED,
    formats_setting="screenshot_allowed_formats",
    max_size_setting="screenshot_max_size_bytes",
    default_formats=("PNG", "JPEG"),
    default_max_size=10 * 1024 * 1024,
    refused_format="WEBP",
    refused_extension=".webp",
    refused_content_type="image/webp",
    directory="assets/link",
    group="link",
    content_url_field="screenshot_content_url",
    status_field="screenshot_sync_status",
)

_OTHER = {_THUMBNAIL: _SCREENSHOT, _SCREENSHOT: _THUMBNAIL}


@pytest.fixture(params=[_THUMBNAIL, _SCREENSHOT], ids=lambda subresource: subresource.name)
def subresource(request) -> _Subresource:
    return request.param


async def _persist_owner(
    session,
    owner_type: AssetType,
    *,
    detail_fields: dict | None = None,
    asset_fields: dict | None = None,
):
    """Store an asset of ``owner_type`` and return its detail row."""
    if owner_type == AssetType.YOUTUBE:
        return await persist_youtube_asset(
            session, asset_fields=asset_fields, youtube_fields=detail_fields
        )
    return await persist_link_asset(
        session, asset_fields=asset_fields, link_fields=detail_fields
    )


def _stored_name_pattern(subresource: _Subresource, detail, extension: str) -> str:
    stem = (
        f"yt_thumb_{detail.video_id}"
        if subresource is _THUMBNAIL
        else f"link_screenshot_{detail.asset_item_id}"
    )
    return (
        f"{re.escape(subresource.directory)}/{re.escape(stem)}"
        f"_[0-9a-f]{{32}}{re.escape(extension)}"
    )


def _stored_state(subresource: _Subresource, detail) -> tuple:
    return (
        getattr(detail, subresource.path_column),
        getattr(detail, subresource.status_column),
        getattr(detail, subresource.synced_at_column),
    )


def _write_stored_file(upload_root: Path, relative_path: str, content: bytes) -> Path:
    path = upload_root / relative_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def _files_below(upload_root: Path) -> dict[str, bytes]:
    if not upload_root.exists():
        return {}
    return {
        path.relative_to(upload_root).as_posix(): path.read_bytes()
        for path in upload_root.rglob("*")
        if path.is_file()
    }


def _utc_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


async def _serialized_item(session, item_id: int) -> dict:
    asset = await AssetItemService(session=session).get_asset_by_id(
        item_id, options=AssetItemRepository.detail_load_options()
    )
    return jsonable_encoder({"item": serialize_asset_item(asset)})


def _upload(client: TestClient, url: str, content: bytes, *, name: str, content_type: str):
    return client.put(url, files={"file": (name, content, content_type)})


def _upload_jpeg(client: TestClient, url: str, content: bytes | None = None):
    return _upload(
        client,
        url,
        image_bytes("JPEG") if content is None else content,
        name="picture.jpg",
        content_type="image/jpeg",
    )


async def test_upload_stores_the_image_and_marks_the_row_manual(
    assets_api_client, configure_upload_dirs, async_db_test, subresource
):
    detail = await _persist_owner(async_db_test, subresource.owner_type)
    item_id = detail.asset_item_id
    image = image_bytes("PNG")
    before = _utc_naive(datetime.now(timezone.utc))

    response = _upload(
        assets_api_client,
        subresource.url(item_id),
        image,
        name="picture.png",
        content_type="image/png",
    )

    after = _utc_naive(datetime.now(timezone.utc))
    assert response.status_code == 200
    await async_db_test.refresh(detail)
    stored_path, status, synced_at = _stored_state(subresource, detail)
    assert re.fullmatch(_stored_name_pattern(subresource, detail, ".png"), stored_path)
    assert status == subresource.manual_status
    assert before <= _utc_naive(synced_at) <= after
    assert _files_below(configure_upload_dirs) == {stored_path: image}
    body = response.json()
    assert body == await _serialized_item(async_db_test, item_id)
    assert body["item"]["id"] == item_id
    assert body["item"][subresource.status_field] == "manual"
    assert (
        body["item"][subresource.content_url_field]
        == f"/media/assets/{item_id}/{subresource.name}"
    )


@pytest.mark.parametrize(
    ("image_format", "upload_name", "content_type", "stored_extension"),
    [
        pytest.param("JPEG", "picture.jpeg", "image/jpeg", ".jpg", id="jpeg"),
        pytest.param("PNG", "PICTURE.PNG", "image/png", ".png", id="upper-case-name"),
    ],
)
async def test_upload_names_the_file_after_the_detected_image_format(
    assets_api_client,
    configure_upload_dirs,
    async_db_test,
    subresource,
    image_format,
    upload_name,
    content_type,
    stored_extension,
):
    detail = await _persist_owner(async_db_test, subresource.owner_type)

    response = _upload(
        assets_api_client,
        subresource.url(detail.asset_item_id),
        image_bytes(image_format),
        name=upload_name,
        content_type=content_type,
    )

    assert response.status_code == 200
    await async_db_test.refresh(detail)
    stored_path = getattr(detail, subresource.path_column)
    assert re.fullmatch(
        _stored_name_pattern(subresource, detail, stored_extension), stored_path
    )


async def test_upload_replaces_the_previous_file_and_its_sync_state(
    assets_api_client, configure_upload_dirs, async_db_test, subresource
):
    previous_path = f"{subresource.directory}/previous.png"
    _write_stored_file(configure_upload_dirs, previous_path, b"previous")
    detail = await _persist_owner(
        async_db_test,
        subresource.owner_type,
        detail_fields={
            subresource.path_column: previous_path,
            subresource.status_column: subresource.synced_status,
            subresource.synced_at_column: datetime(2020, 1, 1, tzinfo=timezone.utc),
        },
    )
    image = image_bytes("JPEG", color="blue")

    response = _upload_jpeg(assets_api_client, subresource.url(detail.asset_item_id), image)

    assert response.status_code == 200
    await async_db_test.refresh(detail)
    stored_path, status, synced_at = _stored_state(subresource, detail)
    assert stored_path != previous_path
    assert status == subresource.manual_status
    assert _utc_naive(synced_at) > datetime(2020, 1, 2)
    assert _files_below(configure_upload_dirs) == {stored_path: image}


async def test_every_upload_gets_its_own_file_name(
    assets_api_client, configure_upload_dirs, async_db_test, subresource
):
    detail = await _persist_owner(async_db_test, subresource.owner_type)
    url = subresource.url(detail.asset_item_id)
    first_image = image_bytes("JPEG", color="red")
    second_image = image_bytes("JPEG", color="blue")

    assert _upload_jpeg(assets_api_client, url, first_image).status_code == 200
    await async_db_test.refresh(detail)
    first_path = getattr(detail, subresource.path_column)
    assert _upload_jpeg(assets_api_client, url, second_image).status_code == 200
    await async_db_test.refresh(detail)
    second_path = getattr(detail, subresource.path_column)

    assert first_path != second_path
    assert _files_below(configure_upload_dirs) == {second_path: second_image}


async def test_upload_leaves_a_previous_path_outside_the_upload_root_alone(
    assets_api_client, configure_upload_dirs, async_db_test, subresource
):
    outside = configure_upload_dirs.parent / "outside.png"
    outside.write_bytes(b"outside")
    detail = await _persist_owner(
        async_db_test,
        subresource.owner_type,
        detail_fields={subresource.path_column: "../outside.png"},
    )

    response = _upload_jpeg(assets_api_client, subresource.url(detail.asset_item_id))

    # The file outside the upload root must stay. That the upload succeeds is
    # recorded as it is today; it is not a requirement.
    assert response.status_code == 200
    assert outside.read_bytes() == b"outside"
    await async_db_test.refresh(detail)
    assert getattr(detail, subresource.path_column).startswith(
        f"{subresource.directory}/"
    )


async def _persist_asset_the_route_refuses(session, subresource, kind: str) -> int:
    """Return the id of an asset that has no such subresource."""
    if kind == "missing":
        detail = await _persist_owner(session, subresource.owner_type)
        return detail.asset_item_id + 1000
    if kind == "soft-deleted":
        detail = await _persist_owner(
            session,
            subresource.owner_type,
            asset_fields={"deleted_at": datetime.now(timezone.utc) - timedelta(days=1)},
        )
        return detail.asset_item_id
    if kind == "other-subresource-owner":
        detail = await _persist_owner(session, _OTHER[subresource].owner_type)
        return detail.asset_item_id
    assert kind == "image"
    asset = make_test_asset_item(
        title="an image asset",
        type=AssetType.IMAGE,
        storage_path="",
        size_bytes=0,
        note="",
        meta={},
    )
    session.add(asset)
    await session.flush()
    return asset.id


_REFUSED_ASSETS = ["missing", "soft-deleted", "other-subresource-owner", "image"]


@pytest.mark.parametrize("kind", _REFUSED_ASSETS)
async def test_upload_reports_not_found_for_an_asset_without_the_subresource(
    assets_api_client, configure_upload_dirs, async_db_test, subresource, kind
):
    item_id = await _persist_asset_the_route_refuses(async_db_test, subresource, kind)

    response = _upload_jpeg(assets_api_client, subresource.url(item_id))

    assert response.status_code == 404
    assert response.json() == {"detail": subresource.asset_not_found}
    assert _files_below(configure_upload_dirs) == {}


@pytest.mark.parametrize("kind", _REFUSED_ASSETS)
async def test_delete_reports_not_found_for_an_asset_without_the_subresource(
    assets_api_client, configure_upload_dirs, async_db_test, subresource, kind
):
    item_id = await _persist_asset_the_route_refuses(async_db_test, subresource, kind)

    response = assets_api_client.delete(subresource.url(item_id))

    assert response.status_code == 404
    assert response.json() == {"detail": subresource.asset_not_found}


async def test_a_soft_deleted_owner_keeps_its_stored_file_and_state(
    assets_api_client, configure_upload_dirs, async_db_test, subresource
):
    stored_path = f"{subresource.directory}/kept.png"
    _write_stored_file(configure_upload_dirs, stored_path, b"kept")
    synced_at = datetime(2020, 1, 1, tzinfo=timezone.utc)
    detail = await _persist_owner(
        async_db_test,
        subresource.owner_type,
        asset_fields={"deleted_at": datetime.now(timezone.utc) - timedelta(days=1)},
        detail_fields={
            subresource.path_column: stored_path,
            subresource.status_column: subresource.synced_status,
            subresource.synced_at_column: synced_at,
        },
    )
    url = subresource.url(detail.asset_item_id)

    upload_response = _upload_jpeg(assets_api_client, url)
    delete_response = assets_api_client.delete(url)

    assert upload_response.status_code == 404
    assert delete_response.status_code == 404
    await async_db_test.refresh(detail)
    path, status, kept_synced_at = _stored_state(subresource, detail)
    assert (path, status) == (stored_path, subresource.synced_status)
    assert _utc_naive(kept_synced_at) == _utc_naive(synced_at)
    assert _files_below(configure_upload_dirs) == {stored_path: b"kept"}


def _refused_uploads(subresource: _Subresource) -> dict[str, tuple[bytes, str, str, str]]:
    """Upload name -> (content, file name, content type, expected detail)."""
    formats = ", ".join(subresource.default_formats)
    return {
        "format-not-allowed": (
            image_bytes(subresource.refused_format),
            f"picture{subresource.refused_extension}",
            subresource.refused_content_type,
            f"Image format must be one of: {formats}",
        ),
        "not-an-image": (
            b"\x89PNG\r\n\x1a\n" + b"not an image",
            "picture.png",
            "image/png",
            "Invalid image file",
        ),
        "content-of-another-type": (
            image_bytes("JPEG"),
            "picture.png",
            "image/png",
            "MIME type 'image/jpeg' not allowed",
        ),
        "content-type-not-allowed": (
            image_bytes("PNG"),
            "picture.png",
            "image/bmp",
            "MIME type 'image/bmp' not allowed",
        ),
    }


@pytest.mark.parametrize(
    "case",
    [
        "format-not-allowed",
        "not-an-image",
        "content-of-another-type",
        "content-type-not-allowed",
    ],
)
async def test_upload_refuses_a_file_that_is_not_an_allowed_image(
    assets_api_client, configure_upload_dirs, async_db_test, subresource, case
):
    stored_path = f"{subresource.directory}/kept.png"
    _write_stored_file(configure_upload_dirs, stored_path, b"kept")
    synced_at = datetime(2020, 1, 1, tzinfo=timezone.utc)
    detail = await _persist_owner(
        async_db_test,
        subresource.owner_type,
        detail_fields={
            subresource.path_column: stored_path,
            subresource.status_column: subresource.synced_status,
            subresource.synced_at_column: synced_at,
        },
    )
    content, name, content_type, expected_detail = _refused_uploads(subresource)[case]

    response = _upload(
        assets_api_client,
        subresource.url(detail.asset_item_id),
        content,
        name=name,
        content_type=content_type,
    )

    assert response.status_code == 400
    assert response.json() == {"detail": expected_detail}
    await async_db_test.refresh(detail)
    path, status, kept_synced_at = _stored_state(subresource, detail)
    assert (path, status) == (stored_path, subresource.synced_status)
    assert _utc_naive(kept_synced_at) == _utc_naive(synced_at)
    assert _files_below(configure_upload_dirs) == {stored_path: b"kept"}


async def test_upload_refuses_a_file_extension_that_is_not_allowed(
    assets_api_client, configure_upload_dirs, async_db_test, subresource
):
    detail = await _persist_owner(async_db_test, subresource.owner_type)

    response = _upload(
        assets_api_client,
        subresource.url(detail.asset_item_id),
        image_bytes("BMP"),
        name="picture.bmp",
        content_type="image/bmp",
    )

    assert response.status_code == 400
    assert response.json()["detail"].startswith(
        "File extension '.bmp' not allowed. Allowed: "
    )
    assert _files_below(configure_upload_dirs) == {}


async def test_upload_refuses_an_image_with_too_many_pixels(
    assets_api_client, configure_upload_dirs, async_db_test, subresource, monkeypatch
):
    detail = await _persist_owner(async_db_test, subresource.owner_type)
    monkeypatch.setattr(fast_domain_config.assets, "image_max_pixels", 5)

    response = _upload_jpeg(
        assets_api_client,
        subresource.url(detail.asset_item_id),
        image_bytes("JPEG", size=(2, 3)),
    )

    assert response.status_code == 400
    assert response.json() == {"detail": "image exceeds max pixel count of 5"}
    assert _files_below(configure_upload_dirs) == {}


async def test_upload_reads_the_size_limit_of_its_own_setting_on_every_request(
    assets_api_client, configure_upload_dirs, async_db_test, subresource, monkeypatch
):
    detail = await _persist_owner(async_db_test, subresource.owner_type)
    url = subresource.url(detail.asset_item_id)
    image = image_bytes("JPEG")
    assets_config = fast_domain_config.assets

    monkeypatch.setattr(assets_config, subresource.max_size_setting, len(image) - 1)
    too_large = _upload_jpeg(assets_api_client, url, image)
    monkeypatch.setattr(assets_config, subresource.max_size_setting, len(image))
    monkeypatch.setattr(assets_config, _OTHER[subresource].max_size_setting, 1)
    accepted = _upload_jpeg(assets_api_client, url, image)

    assert too_large.status_code == 400
    assert too_large.json() == {
        "detail": f"File too large ({len(image)} bytes). Max size: 0.0MB"
    }
    assert accepted.status_code == 200
    await async_db_test.refresh(detail)
    assert _files_below(configure_upload_dirs) == {
        getattr(detail, subresource.path_column): image
    }


async def test_upload_reads_the_allowed_formats_of_its_own_setting_on_every_request(
    assets_api_client, configure_upload_dirs, async_db_test, subresource, monkeypatch
):
    detail = await _persist_owner(async_db_test, subresource.owner_type)
    url = subresource.url(detail.asset_item_id)
    gif = image_bytes("GIF")
    assets_config = fast_domain_config.assets

    monkeypatch.setattr(assets_config, subresource.formats_setting, ["GIF"])
    monkeypatch.setattr(assets_config, _OTHER[subresource].formats_setting, ["PNG"])
    refused = _upload_jpeg(assets_api_client, url)
    accepted = _upload(
        assets_api_client, url, gif, name="picture.gif", content_type="image/gif"
    )

    assert refused.status_code == 400
    assert refused.json() == {"detail": "Image format must be one of: GIF"}
    assert accepted.status_code == 200
    await async_db_test.refresh(detail)
    stored_path = getattr(detail, subresource.path_column)
    assert re.fullmatch(_stored_name_pattern(subresource, detail, ".gif"), stored_path)
    assert _files_below(configure_upload_dirs) == {stored_path: gif}


async def test_delete_removes_the_file_and_resets_the_sync_state(
    assets_api_client, configure_upload_dirs, async_db_test, subresource
):
    stored_path = f"{subresource.directory}/stored.png"
    _write_stored_file(configure_upload_dirs, stored_path, b"stored")
    detail = await _persist_owner(
        async_db_test,
        subresource.owner_type,
        detail_fields={
            subresource.path_column: stored_path,
            subresource.status_column: subresource.manual_status,
            subresource.synced_at_column: datetime(2020, 1, 1, tzinfo=timezone.utc),
        },
    )
    item_id = detail.asset_item_id

    response = assets_api_client.delete(subresource.url(item_id))

    assert response.status_code == 200
    await async_db_test.refresh(detail)
    assert _stored_state(subresource, detail) == (None, subresource.none_status, None)
    assert _files_below(configure_upload_dirs) == {}
    body = response.json()
    assert body == await _serialized_item(async_db_test, item_id)
    assert body["item"]["id"] == item_id
    assert body["item"][subresource.status_field] == "none"
    assert body["item"][subresource.content_url_field] is None


@pytest.mark.parametrize(
    "stored_path",
    [
        pytest.param(None, id="nothing-stored"),
        pytest.param("", id="empty-path"),
        pytest.param("assets/gone/missing.png", id="file-already-gone"),
    ],
)
async def test_delete_resets_the_sync_state_when_there_is_no_file_to_remove(
    assets_api_client, configure_upload_dirs, async_db_test, subresource, stored_path
):
    detail = await _persist_owner(
        async_db_test,
        subresource.owner_type,
        detail_fields={
            subresource.path_column: stored_path,
            subresource.status_column: subresource.synced_status,
            subresource.synced_at_column: datetime(2020, 1, 1, tzinfo=timezone.utc),
        },
    )

    response = assets_api_client.delete(subresource.url(detail.asset_item_id))

    assert response.status_code == 200
    await async_db_test.refresh(detail)
    assert _stored_state(subresource, detail) == (None, subresource.none_status, None)
    assert response.json()["item"][subresource.status_field] == "none"


async def test_delete_leaves_a_stored_path_outside_the_upload_root_alone(
    assets_api_client, configure_upload_dirs, async_db_test, subresource
):
    outside = configure_upload_dirs.parent / "outside.png"
    outside.write_bytes(b"outside")
    detail = await _persist_owner(
        async_db_test,
        subresource.owner_type,
        detail_fields={subresource.path_column: "../outside.png"},
    )

    response = assets_api_client.delete(subresource.url(detail.asset_item_id))

    # The file outside the upload root must stay. That the request succeeds and
    # clears the row is recorded as it is today; it is not a requirement.
    assert response.status_code == 200
    assert outside.read_bytes() == b"outside"
    await async_db_test.refresh(detail)
    assert _stored_state(subresource, detail) == (None, subresource.none_status, None)


async def test_upload_and_delete_leave_the_other_columns_of_the_row_alone(
    assets_api_client, configure_upload_dirs, async_db_test, subresource
):
    detail = await _persist_owner(async_db_test, subresource.owner_type)
    url = subresource.url(detail.asset_item_id)
    written = {
        subresource.path_column,
        subresource.status_column,
        subresource.synced_at_column,
        "updated_at",
    }

    def other_columns() -> dict:
        return {
            column.key: getattr(detail, column.key)
            for column in type(detail).__table__.columns
            if column.key not in written
        }

    await async_db_test.refresh(detail)
    before = other_columns()

    assert _upload_jpeg(assets_api_client, url).status_code == 200
    await async_db_test.refresh(detail)
    after_upload = other_columns()
    assert assets_api_client.delete(url).status_code == 200
    await async_db_test.refresh(detail)

    assert after_upload == before
    assert other_columns() == before


_SERVICE_MODULE = "fast_domain.assets.services.asset_image_subresource_service"


def _record_steps(monkeypatch, session) -> list[tuple]:
    """Record the database and file steps of the next requests, in order.

    Every step still runs. Each entry is the name of the step followed by the
    values the step was given.
    """
    steps: list[tuple] = []
    stage_upload = file_upload_service.stage_upload
    commit_staged_upload = file_upload_service.commit_staged_upload
    discard_staged_upload = file_upload_service.discard_staged_upload
    delete_file = file_upload_service.delete_file
    get_asset_by_id = AssetItemService.get_asset_by_id
    commit = session.commit

    async def recording_stage_upload(file, **kwargs):
        steps.append(("stage", kwargs))
        return await stage_upload(file, **kwargs)

    async def recording_commit_staged_upload(staged, **kwargs):
        steps.append(("store", kwargs))
        return await commit_staged_upload(staged, **kwargs)

    async def recording_discard_staged_upload(staged):
        steps.append(("discard",))
        return await discard_staged_upload(staged)

    def recording_delete_file(file_path):
        steps.append(("delete", file_path))
        return delete_file(file_path)

    async def recording_get_asset_by_id(self, asset_id, **kwargs):
        steps.append(("load", asset_id))
        return await get_asset_by_id(self, asset_id, **kwargs)

    async def recording_commit():
        steps.append(("commit",))
        await commit()

    def recording_validate_image_path(path, *, allowed_formats=None):
        steps.append(("validate", allowed_formats))
        return validate_image_path(path, allowed_formats=allowed_formats)

    monkeypatch.setattr(file_upload_service, "stage_upload", recording_stage_upload)
    monkeypatch.setattr(
        file_upload_service, "commit_staged_upload", recording_commit_staged_upload
    )
    monkeypatch.setattr(
        file_upload_service, "discard_staged_upload", recording_discard_staged_upload
    )
    monkeypatch.setattr(file_upload_service, "delete_file", recording_delete_file)
    monkeypatch.setattr(AssetItemService, "get_asset_by_id", recording_get_asset_by_id)
    monkeypatch.setattr(session, "commit", recording_commit)
    monkeypatch.setattr(
        f"{_SERVICE_MODULE}.validate_image_path", recording_validate_image_path
    )
    return steps


async def test_upload_runs_its_steps_in_order_with_the_values_of_the_subresource(
    assets_api_client, configure_upload_dirs, async_db_test, subresource, monkeypatch
):
    previous_path = f"{subresource.directory}/previous.png"
    _write_stored_file(configure_upload_dirs, previous_path, b"previous")
    detail = await _persist_owner(
        async_db_test,
        subresource.owner_type,
        detail_fields={subresource.path_column: previous_path},
    )
    item_id = detail.asset_item_id
    steps = _record_steps(monkeypatch, async_db_test)

    response = _upload_jpeg(assets_api_client, subresource.url(item_id))

    assert response.status_code == 200
    # The previous file must be deleted only after the row is saved. The rest of
    # the order is recorded as it is today, so that a change of it is noticed.
    store_step = steps[3]
    assert steps == [
        ("load", item_id),
        (
            "stage",
            {
                "upload_kind": "asset",
                "group": subresource.group,
                "max_size": subresource.default_max_size,
            },
        ),
        ("validate", list(subresource.default_formats)),
        store_step,
        ("commit",),
        ("discard",),
        ("delete", previous_path),
        ("load", item_id),
    ]
    assert store_step[0] == "store"
    assert set(store_step[1]) == {"upload_kind", "group", "filename"}
    assert store_step[1]["upload_kind"] == "asset"
    assert store_step[1]["group"] == subresource.group
    await async_db_test.refresh(detail)
    assert getattr(detail, subresource.path_column) == (
        f"{subresource.directory}/{store_step[1]['filename']}"
    )


async def test_delete_runs_its_steps_in_order(
    assets_api_client, configure_upload_dirs, async_db_test, subresource, monkeypatch
):
    stored_path = f"{subresource.directory}/stored.png"
    _write_stored_file(configure_upload_dirs, stored_path, b"stored")
    detail = await _persist_owner(
        async_db_test,
        subresource.owner_type,
        detail_fields={subresource.path_column: stored_path},
    )
    item_id = detail.asset_item_id
    steps = _record_steps(monkeypatch, async_db_test)

    response = assets_api_client.delete(subresource.url(item_id))

    assert response.status_code == 200
    # The file is removed before the row is saved. This records the order as it
    # is today, so that a change of it is noticed; the order is not a requirement.
    assert steps == [
        ("load", item_id),
        ("delete", stored_path),
        ("commit",),
        ("load", item_id),
    ]


async def test_an_unknown_asset_is_refused_before_any_file_step(
    assets_api_client, configure_upload_dirs, async_db_test, subresource, monkeypatch
):
    detail = await _persist_owner(async_db_test, _OTHER[subresource].owner_type)
    item_id = detail.asset_item_id
    url = subresource.url(item_id)
    steps = _record_steps(monkeypatch, async_db_test)

    upload_response = _upload_jpeg(assets_api_client, url)
    delete_response = assets_api_client.delete(url)

    assert upload_response.status_code == 404
    assert delete_response.status_code == 404
    assert steps == [("load", item_id), ("load", item_id)]


async def test_a_refused_image_is_discarded_before_anything_is_stored(
    assets_api_client, configure_upload_dirs, async_db_test, subresource, monkeypatch
):
    detail = await _persist_owner(async_db_test, subresource.owner_type)
    item_id = detail.asset_item_id
    steps = _record_steps(monkeypatch, async_db_test)

    response = _upload(
        assets_api_client,
        subresource.url(item_id),
        image_bytes(subresource.refused_format),
        name=f"picture{subresource.refused_extension}",
        content_type=subresource.refused_content_type,
    )

    assert response.status_code == 400
    assert [step[0] for step in steps] == ["load", "stage", "validate", "discard"]
    assert _files_below(configure_upload_dirs) == {}


async def test_a_too_large_upload_stops_while_it_is_staged(
    assets_api_client, configure_upload_dirs, async_db_test, subresource, monkeypatch
):
    detail = await _persist_owner(async_db_test, subresource.owner_type)
    item_id = detail.asset_item_id
    monkeypatch.setattr(fast_domain_config.assets, subresource.max_size_setting, 1)
    steps = _record_steps(monkeypatch, async_db_test)

    response = _upload_jpeg(assets_api_client, subresource.url(item_id))

    assert response.status_code == 400
    assert steps == [
        ("load", item_id),
        ("stage", {"upload_kind": "asset", "group": subresource.group, "max_size": 1}),
    ]
    assert _files_below(configure_upload_dirs) == {}


async def test_upload_removes_the_new_file_when_the_row_cannot_be_saved(
    assets_api_client, configure_upload_dirs, async_db_test, subresource, monkeypatch
):
    previous_path = f"{subresource.directory}/previous.png"
    _write_stored_file(configure_upload_dirs, previous_path, b"previous")
    detail = await _persist_owner(
        async_db_test,
        subresource.owner_type,
        detail_fields={subresource.path_column: previous_path},
    )
    item_id = detail.asset_item_id
    steps = _record_steps(monkeypatch, async_db_test)

    async def failing_commit():
        steps.append(("commit",))
        raise RuntimeError("the row cannot be saved")

    monkeypatch.setattr(async_db_test, "commit", failing_commit)

    with pytest.raises(RuntimeError, match="the row cannot be saved"):
        _upload_jpeg(assets_api_client, subresource.url(item_id))

    # That the new file is removed and the previous one is kept is the point.
    # The order of the two clean-up steps is recorded as it is today.
    assert [step[0] for step in steps] == [
        "load",
        "stage",
        "validate",
        "store",
        "commit",
        "delete",
        "discard",
    ]
    stored_name = steps[3][1]["filename"]
    assert Path(steps[5][1]).name == stored_name
    assert _files_below(configure_upload_dirs) == {previous_path: b"previous"}


def test_upload_and_delete_reject_an_item_id_that_is_not_a_number(
    assets_api_client, configure_upload_dirs, subresource
):
    url = subresource.url("not-a-number")

    upload_response = _upload_jpeg(assets_api_client, url)
    delete_response = assets_api_client.delete(url)

    assert upload_response.status_code == 422
    assert delete_response.status_code == 422
    assert _files_below(configure_upload_dirs) == {}


async def test_upload_rejects_a_request_without_a_file(
    assets_api_client, configure_upload_dirs, async_db_test, subresource
):
    detail = await _persist_owner(async_db_test, subresource.owner_type)

    response = assets_api_client.put(subresource.url(detail.asset_item_id))

    assert response.status_code == 422
    assert _files_below(configure_upload_dirs) == {}


@pytest.mark.parametrize("method", ["PUT", "DELETE"])
@pytest.mark.parametrize(("role", "status_code"), [("anonymous", 401), ("user", 403)])
def test_upload_and_delete_require_an_admin(
    assets_auth_client: TestClient,
    configure_upload_dirs,
    subresource,
    method: str,
    role: str,
    status_code: int,
):
    request_kwargs = (
        {"files": {"file": ("picture.jpg", image_bytes("JPEG"), "image/jpeg")}}
        if method == "PUT"
        else {}
    )
    if role == "anonymous":
        response = assets_auth_client.request(
            method, subresource.url(1), **request_kwargs
        )
    else:
        user_auth = create_test_user_with_role(
            assets_auth_client,
            email=f"{subresource.name}-{method.lower()}-{role}@example.com",
            role=role,
        )
        response = authenticated_request(
            assets_auth_client,
            method,
            subresource.url(1),
            user_auth["access_token"],
            **request_kwargs,
        )

    assert response.status_code == status_code
    assert _files_below(configure_upload_dirs) == {}
