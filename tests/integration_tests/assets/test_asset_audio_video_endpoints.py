from __future__ import annotations

import io
import json

import pytest
from repom import AsyncBaseRepository
from sqlalchemy.exc import OperationalError

from fast_domain.assets.models.asset_item_audio import AssetItemAudioModel
from fast_domain.assets.models.asset_item_video import AssetItemVideoModel
from fast_domain.assets.repositories.asset_item import AssetItemRepository
from tests.fixtures.images import png_bytes

MP3_BYTES = b"ID3\x04\x00\x00\x00\x00\x00\x00audio data"
MP4_BYTES = b"\x00\x00\x00\x18ftypisom\x00\x00\x00\x00video data"
WEBM_BYTES = b"\x1a\x45\xdf\xa3webm data"


def _post_audio_asset(
    assets_api_client,
    *,
    title: str | None = "Sample Audio",
    group: str = "general",
    audio_bytes: bytes = MP3_BYTES,
    duration_ms: str = "1234",
    note: str = "Sample note",
    meta: dict | None = None,
):
    files = {
        "file": ("sample.mp3", io.BytesIO(audio_bytes), "audio/mpeg"),
    }
    data = {
        "group": group,
        "duration_ms": duration_ms,
        "note": note,
        "meta": json.dumps(meta or {"language": "ja"}),
    }
    if title is not None:
        data["title"] = title
    return assets_api_client.post("/assets/audios", files=files, data=data)


def _post_video_asset(
    assets_api_client,
    *,
    title: str | None = "Sample Video",
    group: str = "general",
    video_bytes: bytes = MP4_BYTES,
    width: str = "1920",
    height: str = "1080",
    fps: str = "30",
    duration_ms: str = "5432",
    codec: str = "h264",
    note: str = "Sample note",
    meta: dict | None = None,
):
    files = {
        "file": ("sample.mp4", io.BytesIO(video_bytes), "video/mp4"),
    }
    data = {
        "group": group,
        "width": width,
        "height": height,
        "fps": fps,
        "duration_ms": duration_ms,
        "codec": codec,
        "note": note,
        "meta": json.dumps(meta or {"language": "ja"}),
    }
    if title is not None:
        data["title"] = title
    return assets_api_client.post("/assets/videos", files=files, data=data)


async def test_create_audio_asset_upload(
    assets_api_client,
    configure_upload_dirs,
    async_db_test,
) -> None:
    audio_bytes = MP3_BYTES
    response = _post_audio_asset(assets_api_client, audio_bytes=audio_bytes)
    assert response.status_code == 200

    item = response.json()["item"]
    assert item["title"] == "Sample Audio"
    assert item["type"] == "audio"
    assert item["size_bytes"] == len(audio_bytes)
    assert item["duration_ms"] == 1234
    assert item["content_url"] == f"/media/assets/{item['id']}"
    assert item["visibility"] == "authenticated"

    repo = AssetItemRepository(session=async_db_test)
    stored_item = await repo.get_by("title", "Sample Audio", single=True)
    assert stored_item is not None
    assert stored_item.storage_path.startswith("assets/general/")

    audio_repo = AsyncBaseRepository(AssetItemAudioModel, session=async_db_test)
    stored_audio_records = await audio_repo.get_by("asset_item_id", stored_item.id)
    assert stored_audio_records
    assert stored_audio_records[0].duration_ms == 1234


def test_create_audio_asset_rejects_image_content(
    assets_api_client,
    configure_upload_dirs,
):
    response = _post_audio_asset(assets_api_client, audio_bytes=png_bytes())

    assert response.status_code in {400, 422}


async def test_create_video_asset_upload(
    assets_api_client,
    configure_upload_dirs,
    async_db_test,
) -> None:
    video_bytes = MP4_BYTES
    response = _post_video_asset(assets_api_client, video_bytes=video_bytes)
    assert response.status_code == 200

    item = response.json()["item"]
    assert item["title"] == "Sample Video"
    assert item["type"] == "video"
    assert item["size_bytes"] == len(video_bytes)
    assert item["width"] == 1920
    assert item["height"] == 1080
    assert item["fps"] == 30
    assert item["duration_ms"] == 5432
    assert item["codec"] == "h264"
    assert item["content_url"] == f"/media/assets/{item['id']}"
    assert item["visibility"] == "authenticated"

    repo = AssetItemRepository(session=async_db_test)
    stored_item = await repo.get_by("title", "Sample Video", single=True)
    assert stored_item is not None

    video_repo = AsyncBaseRepository(AssetItemVideoModel, session=async_db_test)
    stored_video_records = await video_repo.get_by("asset_item_id", stored_item.id)
    assert stored_video_records
    assert stored_video_records[0].width == 1920
    assert stored_video_records[0].height == 1080
    assert stored_video_records[0].fps == 30
    assert stored_video_records[0].duration_ms == 5432
    assert stored_video_records[0].codec == "h264"


def test_create_audio_asset_upload_with_group_override(
    assets_api_client,
    configure_upload_dirs,
) -> None:
    response = _post_audio_asset(
        assets_api_client,
        group="anime",
        audio_bytes=MP3_BYTES,
    )

    assert response.status_code == 200
    item = response.json()["item"]
    assert item["content_url"] == f"/media/assets/{item['id']}"


async def test_update_audio_asset_allows_title_and_note_only(
    assets_api_client,
    configure_upload_dirs,
    async_db_test,
) -> None:
    create_response = _post_audio_asset(assets_api_client, title="Before Audio", note="before note")
    assert create_response.status_code == 200

    item_id = create_response.json()["item"]["id"]
    update_response = assets_api_client.patch(
        f"/assets/items/{item_id}",
        json={
            "title": "After Audio",
            "note": "after note",
        },
    )

    assert update_response.status_code == 200
    item = update_response.json()["item"]
    assert item["title"] == "After Audio"
    assert item["note"] == "after note"
    assert item["duration_ms"] == 1234

    repo = AssetItemRepository(session=async_db_test)
    stored_item = await repo.get_by_id(item_id)
    assert stored_item is not None
    assert stored_item.title == "After Audio"
    assert stored_item.note == "after note"

    audio_repo = AsyncBaseRepository(AssetItemAudioModel, session=async_db_test)
    stored_audio_records = await audio_repo.get_by("asset_item_id", item_id)
    assert stored_audio_records[0].duration_ms == 1234


def test_update_audio_asset_rejects_duration_change(
    assets_api_client,
    configure_upload_dirs,
) -> None:
    create_response = _post_audio_asset(assets_api_client)
    assert create_response.status_code == 200

    item_id = create_response.json()["item"]["id"]
    update_response = assets_api_client.patch(
        f"/assets/items/{item_id}",
        json={
            "duration_ms": 9999,
        },
    )

    assert update_response.status_code == 422
    assert any(
        detail["type"] == "extra_forbidden" and detail["loc"][-1] == "duration_ms"
        for detail in update_response.json()["detail"]
    )


async def test_update_audio_asset_allows_license_metadata(
    assets_api_client,
    configure_upload_dirs,
    async_db_test,
) -> None:
    create_response = _post_audio_asset(assets_api_client, title="License Audio")
    assert create_response.status_code == 200

    item_id = create_response.json()["item"]["id"]
    update_response = assets_api_client.patch(
        f"/assets/items/{item_id}",
        json={
            "license_status": "approved",
            "license_url": "https://example.com/license",
            "license_note": "cleared for commercial use",
            "attribution": "Photo by Example",
        },
    )

    assert update_response.status_code == 200
    item = update_response.json()["item"]
    assert item["license_status"] == "approved"
    assert item["license_url"] == "https://example.com/license"
    assert item["license_note"] == "cleared for commercial use"
    assert item["attribution"] == "Photo by Example"

    repo = AssetItemRepository(session=async_db_test)
    stored_item = await repo.get_by_id(item_id)
    assert stored_item is not None
    assert stored_item.license_status.value == "approved"
    assert stored_item.license_url == "https://example.com/license"


def test_update_audio_asset_rejects_invalid_license_status(
    assets_api_client,
    configure_upload_dirs,
) -> None:
    create_response = _post_audio_asset(assets_api_client)
    assert create_response.status_code == 200

    item_id = create_response.json()["item"]["id"]
    update_response = assets_api_client.patch(
        f"/assets/items/{item_id}",
        json={
            "license_status": "not_a_valid_status",
        },
    )

    assert update_response.status_code == 422


def test_update_asset_rejects_title_longer_than_database_column(
    assets_api_client,
):
    response = assets_api_client.patch(
        "/assets/items/1",
        json={"title": "x" * 300},
    )

    assert response.status_code == 422


def test_update_asset_internal_error_hides_sql_and_driver_message(
    assets_api_client,
    configure_upload_dirs,
    monkeypatch: pytest.MonkeyPatch,
):
    create_response = _post_audio_asset(assets_api_client, title="Before failure")
    assert create_response.status_code == 200
    item_id = create_response.json()["item"]["id"]
    error = OperationalError(
        "UPDATE asset_items SET title='secret'",
        {},
        RuntimeError('connection to server at "10.0.0.5", port 5432 failed'),
    )

    async def fail_save(self, asset):
        raise error

    monkeypatch.setattr(AssetItemRepository, "save", fail_save)

    response = assets_api_client.patch(
        f"/assets/items/{item_id}",
        json={"title": "safe title"},
    )

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal asset service error"}
    assert "UPDATE asset_items" not in response.text
    assert "10.0.0.5" not in response.text


@pytest.mark.parametrize(
    ("path", "filename", "content_type"),
    [
        ("/assets/audios", "sample.mp3", "audio/mpeg"),
        ("/assets/videos", "sample.mp4", "video/mp4"),
        ("/assets/images", "sample.png", "image/png"),
    ],
)
def test_create_asset_rejects_long_multipart_title(
    assets_api_client,
    path,
    filename,
    content_type,
):
    response = assets_api_client.post(
        path,
        data={"title": "x" * 300},
        files={"file": (filename, b"file bytes", content_type)},
    )

    assert response.status_code == 422


def test_create_audio_asset_generates_title_from_filename(
    assets_api_client,
    configure_upload_dirs,
) -> None:
    response = _post_audio_asset(
        assets_api_client,
        title=None,
        audio_bytes=MP3_BYTES,
    )

    assert response.status_code == 200
    assert response.json()["item"]["title"] == "sample"


def test_create_video_asset_generates_title_from_filename(
    assets_api_client,
    configure_upload_dirs,
) -> None:
    response = _post_video_asset(
        assets_api_client,
        title="   ",
        video_bytes=MP4_BYTES,
    )

    assert response.status_code == 200
    assert response.json()["item"]["title"] == "sample"


def test_create_video_asset_rejects_non_mp4(
    assets_api_client,
    configure_upload_dirs,
) -> None:
    files = {
        "file": ("sample.webm", io.BytesIO(WEBM_BYTES), "video/webm"),
    }
    data = {
        "title": "Non-MP4 Video Test",
    }

    response = assets_api_client.post("/assets/videos", files=files, data=data)
    assert response.status_code == 422
    assert response.json()["detail"] == "Only mp4 video files are supported"
