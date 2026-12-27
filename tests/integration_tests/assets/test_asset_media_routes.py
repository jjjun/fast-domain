from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fast_domain.assets.models.asset_item import (
    AssetType,
    AssetVisibility,
)
from fast_domain.assets.models.asset_item_youtube import (
    YoutubeDownloadStatus,
)
from fast_domain.assets.services.asset_purge_service import AssetPurgeService
from fast_domain.auth.backend import get_jwt_strategy
from fast_domain.auth.models import User
from fast_domain.config import config as fast_domain_config
from fast_domain.testing import authenticated_request, create_test_user_with_role
from tests.fixtures.assets import (
    make_test_asset_item,
    persist_link_asset,
    persist_youtube_asset,
)
from tests.fixtures.images import image_bytes, image_file
from tests.fixtures.upload_tree import (
    STORED_PATHS_OF_THE_INSIDE_FILE,
    STORED_PATHS_OUTSIDE_THE_ROOT,
    WINDOWS_ONLY,
    build_upload_tree,
    link_directory,
    link_file,
)


def _create_image_asset(
    client: TestClient,
    token: str,
    *,
    title: str,
    visibility: str,
    color: str = "red",
) -> dict:
    response = authenticated_request(
        client,
        "POST",
        "/assets/images",
        token,
        files={"file": ("poster.png", image_file(size=(32, 32), color=color), "image/png")},
        data={
            "title": title,
            "width": "32",
            "height": "32",
            "note": "",
            "meta": "{}",
            "visibility": visibility,
        },
    )
    assert response.status_code == 200
    return response.json()["item"]


async def _create_youtube_download_asset(
    async_db_test,
    *,
    title: str,
    visibility: AssetVisibility,
    storage_path: str,
) -> int:
    youtube = await persist_youtube_asset(
        async_db_test,
        title=title,
        video_id=f"{title}-id",
        download_requested=True,
        download_status=YoutubeDownloadStatus.DOWNLOADED,
        asset_fields={"visibility": visibility},
        youtube_fields={
            "thumbnail_url": "",
            "download_storage_path": storage_path,
            "download_size_bytes": 5,
        },
    )
    return youtube.asset_item_id


async def _create_youtube_thumbnail_asset(
    async_db_test,
    *,
    title: str,
    visibility: AssetVisibility,
    storage_path: str,
) -> int:
    youtube = await persist_youtube_asset(
        async_db_test,
        title=title,
        video_id=f"{title}-id",
        asset_fields={"visibility": visibility},
        youtube_fields={"thumbnail_url": "", "thumbnail_storage_path": storage_path},
    )
    return youtube.asset_item_id


async def _create_link_screenshot_asset(
    async_db_test,
    *,
    title: str,
    visibility: AssetVisibility,
    storage_path: str,
) -> int:
    link = await persist_link_asset(
        async_db_test,
        title=title,
        url=f"https://example.com/{title}",
        asset_fields={"visibility": visibility},
        link_fields={"screenshot_storage_path": storage_path},
    )
    return link.asset_item_id


def test_media_asset_public_allows_unauthenticated_cookie_access(
    assets_auth_client,
    configure_upload_dirs,
):
    client = assets_auth_client

    admin_auth = create_test_user_with_role(
        client,
        email="media-admin-public@example.com",
        role="admin",
    )
    item = _create_image_asset(
        client,
        admin_auth["access_token"],
        title="Public Poster",
        visibility="public",
    )

    client.cookies.clear()
    response = client.get(item["content_url"])

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "public, max-age=3600"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.content


def test_media_asset_honors_conditional_and_range_requests(
    assets_auth_client,
    configure_upload_dirs,
):
    client = assets_auth_client

    admin_auth = create_test_user_with_role(
        client,
        email="media-conditional-admin@example.com",
        role="admin",
    )
    item = _create_image_asset(
        client,
        admin_auth["access_token"],
        title="Conditional Poster",
        visibility="public",
    )

    client.cookies.clear()
    initial_response = client.get(item["content_url"])
    etag = initial_response.headers["etag"]
    last_modified = initial_response.headers["last-modified"]

    matching_response = client.get(
        item["content_url"], headers={"If-None-Match": etag}
    )
    assert matching_response.status_code == 304
    assert matching_response.content == b""
    assert matching_response.headers["etag"] == etag
    assert matching_response.headers["cache-control"] == "public, max-age=3600"
    assert matching_response.headers["x-content-type-options"] == "nosniff"

    modified_since_response = client.get(
        item["content_url"], headers={"If-Modified-Since": last_modified}
    )
    assert modified_since_response.status_code == 304
    assert modified_since_response.content == b""

    stale_response = client.get(
        item["content_url"], headers={"If-None-Match": '"stale"'}
    )
    assert stale_response.status_code == 200
    assert stale_response.content == initial_response.content

    range_response = client.get(
        item["content_url"],
        headers={"Range": "bytes=0-3", "If-Range": etag},
    )
    assert range_response.status_code == 206
    assert range_response.content == initial_response.content[:4]


def test_media_asset_authenticated_requires_logged_in_cookie(
    assets_auth_client,
    configure_upload_dirs,
):
    client = assets_auth_client

    admin_auth = create_test_user_with_role(
        client,
        email="media-admin-authenticated@example.com",
        role="admin",
    )
    item = _create_image_asset(
        client,
        admin_auth["access_token"],
        title="Members Poster",
        visibility="authenticated",
        color="blue",
    )

    client.cookies.clear()
    anonymous_response = client.get(item["content_url"])
    assert anonymous_response.status_code == 401

    create_test_user_with_role(
        client,
        email="media-user-authenticated@example.com",
        role="user",
    )
    user_response = client.get(item["content_url"])
    assert user_response.status_code == 200
    assert user_response.headers["content-type"] == "image/png"
    assert user_response.headers["cache-control"] == "private, no-store"

    client.cookies.clear()
    conditional_response = client.get(
        item["content_url"], headers={"If-None-Match": user_response.headers["etag"]}
    )
    assert conditional_response.status_code == 401


def test_media_asset_admin_forbids_non_admin_cookie(
    assets_auth_client,
    configure_upload_dirs,
):
    client = assets_auth_client

    admin_auth = create_test_user_with_role(
        client,
        email="media-admin-only@example.com",
        role="admin",
    )
    item = _create_image_asset(
        client,
        admin_auth["access_token"],
        title="Admin Poster",
        visibility="admin",
        color="green",
    )

    client.cookies.clear()
    create_test_user_with_role(
        client,
        email="media-user-forbidden@example.com",
        role="user",
    )
    user_response = client.get(item["content_url"])
    assert user_response.status_code == 403

    create_test_user_with_role(
        client,
        email="media-admin-allowed@example.com",
        role="admin",
    )
    admin_response = client.get(item["content_url"])
    assert admin_response.status_code == 200
    assert admin_response.headers["content-type"] == "image/png"
    assert admin_response.headers["cache-control"] == "private, no-store"


async def test_thumbnail_and_screenshot_cache_control_respects_asset_visibility(
    assets_auth_client,
    configure_upload_dirs,
    async_db_test,
):
    thumbnail_path = configure_upload_dirs / "assets" / "youtube" / "thumb.png"
    screenshot_path = configure_upload_dirs / "assets" / "link" / "screen.png"
    thumbnail_path.parent.mkdir(parents=True, exist_ok=True)
    screenshot_path.parent.mkdir(parents=True, exist_ok=True)
    thumbnail_path.write_bytes(b"thumbnail")
    screenshot_path.write_bytes(b"screenshot")

    public_thumbnail_id = await _create_youtube_thumbnail_asset(
        async_db_test,
        title="yt-thumb-public",
        visibility=AssetVisibility.PUBLIC,
        storage_path="assets/youtube/thumb.png",
    )
    private_screenshot_id = await _create_link_screenshot_asset(
        async_db_test,
        title="link-screen-auth",
        visibility=AssetVisibility.AUTHENTICATED,
        storage_path="assets/link/screen.png",
    )

    client = assets_auth_client

    client.cookies.clear()
    public_response = client.get(f"/media/assets/{public_thumbnail_id}/thumbnail")
    assert public_response.status_code == 200
    assert public_response.headers["cache-control"] == "public, max-age=3600"

    create_test_user_with_role(
        client,
        email="media-cache-user@example.com",
        role="user",
    )
    private_response = client.get(f"/media/assets/{private_screenshot_id}/screenshot")
    assert private_response.status_code == 200
    assert private_response.headers["cache-control"] == "private, no-store"


async def test_mutable_media_returns_updated_bytes_after_overwrite(
    assets_auth_client,
    configure_upload_dirs,
    async_db_test,
):
    screenshot_path = configure_upload_dirs / "assets" / "link" / "screen.png"
    screenshot_path.parent.mkdir(parents=True, exist_ok=True)
    screenshot_path.write_bytes(b"original screenshot")
    screenshot_id = await _create_link_screenshot_asset(
        async_db_test,
        title="link-screen-cache-safety",
        visibility=AssetVisibility.PUBLIC,
        storage_path="assets/link/screen.png",
    )
    client = assets_auth_client

    initial_response = client.get(f"/media/assets/{screenshot_id}/screenshot")
    assert initial_response.status_code == 200

    screenshot_path.write_bytes(b"updated screenshot with a different size")
    updated_response = client.get(
        f"/media/assets/{screenshot_id}/screenshot",
        headers={"If-None-Match": initial_response.headers["etag"]},
    )
    assert updated_response.status_code == 200
    assert updated_response.content == b"updated screenshot with a different size"


# Route suffix of an image subresource -> 404 detail when no image is stored.
_IMAGE_SUBRESOURCE_ROUTES = {
    "/thumbnail": "Thumbnail not found",
    "/screenshot": "Screenshot not found",
}
_IMAGE_SUBRESOURCE_SUFFIXES = list(_IMAGE_SUBRESOURCE_ROUTES)


async def _create_image_subresource_owner(
    async_db_test,
    suffix: str,
    *,
    visibility: AssetVisibility = AssetVisibility.PUBLIC,
    storage_path: str | None,
    deleted_at: datetime | None = None,
) -> int:
    """Store the asset type that ``suffix`` serves, with ``storage_path`` as its image."""
    asset_fields = {"visibility": visibility, "deleted_at": deleted_at}
    if suffix == "/thumbnail":
        youtube = await persist_youtube_asset(
            async_db_test,
            asset_fields=asset_fields,
            youtube_fields={"thumbnail_url": "", "thumbnail_storage_path": storage_path},
        )
        return youtube.asset_item_id
    link = await persist_link_asset(
        async_db_test,
        asset_fields=asset_fields,
        link_fields={"screenshot_storage_path": storage_path},
    )
    return link.asset_item_id


@pytest.mark.parametrize("suffix", _IMAGE_SUBRESOURCE_SUFFIXES)
@pytest.mark.parametrize(
    ("file_name", "image_format", "content_type"),
    [
        pytest.param("picture.png", "PNG", "image/png", id="png"),
        pytest.param("picture.jpg", "JPEG", "image/jpeg", id="jpeg"),
    ],
)
async def test_image_subresource_is_served_with_the_media_headers(
    assets_auth_client,
    configure_upload_dirs,
    async_db_test,
    suffix,
    file_name,
    image_format,
    content_type,
):
    image = image_bytes(image_format)
    stored_path = f"assets/probe/{file_name}"
    file_path = configure_upload_dirs / stored_path
    file_path.parent.mkdir(parents=True)
    file_path.write_bytes(image)
    item_id = await _create_image_subresource_owner(
        async_db_test, suffix, storage_path=stored_path
    )
    client = assets_auth_client
    client.cookies.clear()

    response = client.get(f"/media/assets/{item_id}{suffix}")

    assert response.status_code == 200
    assert response.content == image
    assert response.headers["content-type"] == content_type
    assert response.headers["content-length"] == str(len(image))
    assert response.headers["cache-control"] == "public, max-age=3600"
    assert response.headers["vary"] == "Origin, Cookie"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["etag"]
    assert response.headers["last-modified"]
    assert "content-disposition" not in response.headers


@pytest.mark.parametrize("suffix", _IMAGE_SUBRESOURCE_SUFFIXES)
async def test_image_subresource_asks_signed_in_callers_to_revalidate(
    assets_auth_client,
    configure_upload_dirs,
    async_db_test,
    monkeypatch,
    suffix,
):
    monkeypatch.setattr(
        fast_domain_config.assets,
        "authenticated_media_cache_control",
        "private, max-age=3600",
    )
    stored_path = _write_probe_file(configure_upload_dirs, "assets/probe/picture.png")
    item_id = await _create_image_subresource_owner(
        async_db_test,
        suffix,
        visibility=AssetVisibility.AUTHENTICATED,
        storage_path=stored_path,
    )
    client = assets_auth_client
    client.cookies.clear()
    headers = await _bearer_headers(async_db_test, role="user")

    response = client.get(f"/media/assets/{item_id}{suffix}", headers=headers)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-cache"


@pytest.mark.parametrize("suffix", _IMAGE_SUBRESOURCE_SUFFIXES)
async def test_image_subresource_answers_a_matching_conditional_request_with_304(
    assets_auth_client,
    configure_upload_dirs,
    async_db_test,
    suffix,
):
    stored_path = _write_probe_file(configure_upload_dirs, "assets/probe/picture.png")
    item_id = await _create_image_subresource_owner(
        async_db_test, suffix, storage_path=stored_path
    )
    client = assets_auth_client
    client.cookies.clear()
    url = f"/media/assets/{item_id}{suffix}"
    initial_response = client.get(url)

    matching_response = client.get(
        url, headers={"If-None-Match": initial_response.headers["etag"]}
    )
    modified_since_response = client.get(
        url, headers={"If-Modified-Since": initial_response.headers["last-modified"]}
    )

    assert initial_response.status_code == 200
    assert matching_response.status_code == 304
    assert matching_response.content == b""
    for header in (
        "cache-control",
        "vary",
        "etag",
        "last-modified",
        "x-content-type-options",
    ):
        assert matching_response.headers[header] == initial_response.headers[header]
    assert modified_since_response.status_code == 304
    assert modified_since_response.content == b""


@pytest.mark.parametrize("suffix", _IMAGE_SUBRESOURCE_SUFFIXES)
@pytest.mark.parametrize(
    "stored_path",
    [
        pytest.param(None, id="nothing-stored"),
        pytest.param("", id="empty-path"),
    ],
)
async def test_image_subresource_reports_that_no_image_is_stored(
    assets_auth_client,
    configure_upload_dirs,
    async_db_test,
    suffix,
    stored_path,
):
    item_id = await _create_image_subresource_owner(
        async_db_test, suffix, storage_path=stored_path
    )
    client = assets_auth_client
    client.cookies.clear()

    response = client.get(f"/media/assets/{item_id}{suffix}")

    assert response.status_code == 404
    assert response.json() == {"detail": _IMAGE_SUBRESOURCE_ROUTES[suffix]}


@pytest.mark.parametrize("suffix", _IMAGE_SUBRESOURCE_SUFFIXES)
@pytest.mark.parametrize(
    ("stored_path", "status_code", "detail"),
    [
        pytest.param("assets/probe/missing.png", 404, "File not found", id="missing-file"),
        pytest.param("assets/probe", 404, "File not found", id="directory"),
        pytest.param("../outside.png", 403, "Access denied", id="outside-the-root"),
        pytest.param(
            "../missing.png", 403, "Access denied", id="outside-the-root-missing-file"
        ),
    ],
)
async def test_image_subresource_refuses_a_stored_path_that_it_cannot_serve(
    assets_auth_client,
    configure_upload_dirs,
    async_db_test,
    suffix,
    stored_path,
    status_code,
    detail,
):
    _write_probe_file(configure_upload_dirs, "assets/probe/picture.png")
    (configure_upload_dirs.parent / "outside.png").write_bytes(b"outside")
    item_id = await _create_image_subresource_owner(
        async_db_test, suffix, storage_path=stored_path
    )
    client = assets_auth_client
    client.cookies.clear()

    response = client.get(f"/media/assets/{item_id}{suffix}")

    assert response.status_code == status_code
    assert response.json() == {"detail": detail}


@pytest.mark.parametrize("suffix", _IMAGE_SUBRESOURCE_SUFFIXES)
@pytest.mark.parametrize(
    ("stored_path", "status_code_once_signed_in"),
    [
        pytest.param(None, 404, id="nothing-stored"),
        pytest.param("assets/probe/missing.png", 404, id="missing-file"),
        pytest.param("../outside.png", 403, id="outside-the-root"),
    ],
)
async def test_image_subresource_checks_visibility_before_the_stored_path(
    assets_auth_client,
    configure_upload_dirs,
    async_db_test,
    suffix,
    stored_path,
    status_code_once_signed_in,
):
    (configure_upload_dirs.parent / "outside.png").write_bytes(b"outside")
    item_id = await _create_image_subresource_owner(
        async_db_test,
        suffix,
        visibility=AssetVisibility.AUTHENTICATED,
        storage_path=stored_path,
    )
    client = assets_auth_client
    client.cookies.clear()
    url = f"/media/assets/{item_id}{suffix}"

    anonymous_response = client.get(url)
    signed_in_response = client.get(
        url, headers=await _bearer_headers(async_db_test, role="user")
    )

    assert anonymous_response.status_code == 401
    assert signed_in_response.status_code == status_code_once_signed_in


@pytest.mark.parametrize("suffix", _IMAGE_SUBRESOURCE_SUFFIXES)
async def test_image_subresource_reports_a_missing_or_soft_deleted_asset(
    assets_auth_client,
    configure_upload_dirs,
    async_db_test,
    suffix,
):
    stored_path = _write_probe_file(configure_upload_dirs, "assets/probe/picture.png")
    deleted_id = await _create_image_subresource_owner(
        async_db_test,
        suffix,
        storage_path=stored_path,
        deleted_at=datetime.now(timezone.utc),
    )
    client = assets_auth_client
    client.cookies.clear()

    deleted_response = client.get(f"/media/assets/{deleted_id}{suffix}")
    missing_response = client.get(f"/media/assets/{deleted_id + 1000}{suffix}")

    assert deleted_response.status_code == 404
    assert deleted_response.json() == {"detail": "Asset not found"}
    assert missing_response.status_code == 404
    assert missing_response.json() == {"detail": "Asset not found"}


async def test_youtube_thumbnail_reupload_keeps_live_jpeg_served(
    assets_api_client,
    configure_upload_dirs,
    async_db_test,
):
    client = assets_api_client
    youtube = await persist_youtube_asset(
        async_db_test,
        title="thumbnail-reupload",
        video_id="thumbnail-reupload-id",
        asset_fields={"visibility": AssetVisibility.PUBLIC},
    )
    first_image = image_bytes("JPEG", color="red")
    second_image = image_bytes("JPEG", color="blue")

    first_response = client.put(
        f"/assets/youtubes/{youtube.asset_item_id}/thumbnail",
        files={"file": ("thumbnail.jpg", first_image, "image/jpeg")},
    )
    second_response = client.put(
        f"/assets/youtubes/{youtube.asset_item_id}/thumbnail",
        files={"file": ("thumbnail.jpg", second_image, "image/jpeg")},
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    await async_db_test.refresh(youtube)
    assert youtube.thumbnail_storage_path is not None
    thumbnail_path = configure_upload_dirs / youtube.thumbnail_storage_path
    assert thumbnail_path.is_file()

    media_response = client.get(
        f"/media/assets/{youtube.asset_item_id}/thumbnail"
    )
    assert media_response.status_code == 200
    assert media_response.content == second_image


async def test_link_screenshot_reupload_keeps_live_jpeg_served(
    assets_api_client,
    configure_upload_dirs,
    async_db_test,
):
    client = assets_api_client
    link = await persist_link_asset(
        async_db_test,
        title="screenshot-reupload",
        url="https://example.com/screenshot-reupload",
        asset_fields={"visibility": AssetVisibility.PUBLIC},
    )
    first_image = image_bytes("JPEG", color="red")
    second_image = image_bytes("JPEG", color="blue")

    first_response = client.put(
        f"/assets/links/{link.asset_item_id}/screenshot",
        files={"file": ("screenshot.jpg", first_image, "image/jpeg")},
    )
    second_response = client.put(
        f"/assets/links/{link.asset_item_id}/screenshot",
        files={"file": ("screenshot.jpg", second_image, "image/jpeg")},
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    await async_db_test.refresh(link)
    assert link.screenshot_storage_path is not None
    screenshot_path = configure_upload_dirs / link.screenshot_storage_path
    assert screenshot_path.is_file()

    media_response = client.get(
        f"/media/assets/{link.asset_item_id}/screenshot"
    )
    assert media_response.status_code == 200
    assert media_response.content == second_image


async def test_purging_deleted_youtube_keeps_shared_live_thumbnail_served(
    assets_api_client,
    configure_upload_dirs,
    async_db_test,
):
    client = assets_api_client
    video_id = "shared-thumb-id"
    active_youtube = await persist_youtube_asset(
        async_db_test,
        title="active-shared-thumbnail",
        video_id=video_id,
        asset_fields={"visibility": AssetVisibility.PUBLIC},
    )
    image = image_bytes("JPEG", color="blue")
    upload_response = client.put(
        f"/assets/youtubes/{active_youtube.asset_item_id}/thumbnail",
        files={"file": ("thumbnail.jpg", image, "image/jpeg")},
    )
    assert upload_response.status_code == 200
    await async_db_test.refresh(active_youtube)
    assert active_youtube.thumbnail_storage_path is not None

    deleted_youtube = await persist_youtube_asset(
        async_db_test,
        title="deleted-shared-thumbnail",
        video_id=video_id,
        asset_fields={
            "deleted_at": datetime.now(timezone.utc) - timedelta(days=5),
        },
        youtube_fields={
            "thumbnail_storage_path": active_youtube.thumbnail_storage_path,
        },
    )
    result = await async_db_test.run_sync(
        lambda session: AssetPurgeService(
            session, retention_days=3, upload_root=configure_upload_dirs
        ).purge_asset(deleted_youtube.asset_item_id)
    )

    assert result.status == "purged"
    assert result.file_deleted is False
    thumbnail_path = configure_upload_dirs / active_youtube.thumbnail_storage_path
    assert thumbnail_path.is_file()
    media_response = client.get(
        f"/media/assets/{active_youtube.asset_item_id}/thumbnail"
    )
    assert media_response.status_code == 200
    assert media_response.content == image


async def test_youtube_download_media_public_allows_file_download(
    assets_auth_client,
    configure_upload_dirs,
    async_db_test,
):
    download_path = configure_upload_dirs / "assets" / "youtube" / "download.mp4"
    download_path.parent.mkdir(parents=True, exist_ok=True)
    download_path.write_bytes(b"video")

    client = assets_auth_client

    item_id = await _create_youtube_download_asset(
        async_db_test,
        title="yt-download",
        visibility=AssetVisibility.PUBLIC,
        storage_path="assets/youtube/download.mp4",
    )

    client.cookies.clear()
    response = client.get(f"/media/assets/{item_id}/download")

    assert response.status_code == 200
    assert response.content == b"video"
    assert response.headers["cache-control"] == "public, max-age=3600"
    assert response.headers["content-type"] == "video/mp4"
    assert "content-disposition" not in response.headers


async def test_youtube_download_media_out_of_root_storage_path_returns_403(
    assets_auth_client,
    configure_upload_dirs,
    async_db_test,
):
    outside_path = configure_upload_dirs.parent / "outside.mp4"
    outside_path.write_bytes(b"video")

    client = assets_auth_client

    item_id = await _create_youtube_download_asset(
        async_db_test,
        title="yt-download-escape",
        visibility=AssetVisibility.PUBLIC,
        storage_path="../outside.mp4",
    )

    client.cookies.clear()
    response = client.get(f"/media/assets/{item_id}/download")

    assert response.status_code == 403


async def _get_public_download(client, async_db_test, storage_path: str, title="stored"):
    item_id = await _create_youtube_download_asset(
        async_db_test,
        title=title,
        visibility=AssetVisibility.PUBLIC,
        storage_path=storage_path,
    )
    client.cookies.clear()
    return client.get(f"/media/assets/{item_id}/download")


@pytest.mark.parametrize("stored_path", STORED_PATHS_OF_THE_INSIDE_FILE)
async def test_youtube_download_media_serves_the_file_inside_the_upload_root(
    assets_auth_client, configure_upload_dirs, async_db_test, tmp_path, stored_path
):
    tree = build_upload_tree(tmp_path)

    response = await _get_public_download(
        assets_auth_client, async_db_test, stored_path(tree)
    )

    assert response.status_code == 200
    assert response.content == b"inside"


@pytest.mark.parametrize("stored_path", STORED_PATHS_OUTSIDE_THE_ROOT)
async def test_youtube_download_media_denies_every_path_outside_the_upload_root(
    assets_auth_client, configure_upload_dirs, async_db_test, tmp_path, stored_path
):
    tree = build_upload_tree(tmp_path)

    response = await _get_public_download(
        assets_auth_client, async_db_test, stored_path(tree)
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Access denied"


@pytest.mark.parametrize(
    "stored_path",
    [
        pytest.param("assets/youtube/missing.mp4", id="missing-file"),
        pytest.param("assets/folder", id="directory"),
        pytest.param(".", id="upload-root"),
    ],
)
async def test_youtube_download_media_reports_not_found_unless_the_path_names_a_file(
    assets_auth_client, configure_upload_dirs, async_db_test, tmp_path, stored_path
):
    build_upload_tree(tmp_path)

    response = await _get_public_download(assets_auth_client, async_db_test, stored_path)

    assert response.status_code == 404
    assert response.json()["detail"] == "File not found"


async def test_every_media_route_denies_a_stored_path_outside_the_upload_root(
    assets_auth_client, configure_upload_dirs, async_db_test, tmp_path
):
    build_upload_tree(tmp_path)
    common = {"visibility": AssetVisibility.PUBLIC}
    image = make_test_asset_item(
        title="outside-image",
        type=AssetType.IMAGE,
        storage_path="../outside.mp4",
        size_bytes=7,
        note="",
        meta={},
        **common,
    )
    async_db_test.add(image)
    youtube = await persist_youtube_asset(
        async_db_test,
        title="outside-youtube",
        video_id="outside-youtube-id",
        asset_fields=common,
        youtube_fields={
            "thumbnail_url": "",
            "thumbnail_storage_path": "../outside.mp4",
            "download_storage_path": "../outside.mp4",
            "download_audio_storage_path": "../outside.mp4",
            "download_video_storage_path": "../outside.mp4",
        },
    )
    link = await persist_link_asset(
        async_db_test,
        title="outside-link",
        url="https://example.com/outside-link",
        asset_fields=common,
        link_fields={"screenshot_storage_path": "../outside.mp4"},
    )
    await async_db_test.commit()
    client = assets_auth_client
    client.cookies.clear()

    urls = [
        f"/media/assets/{image.id}",
        f"/media/assets/{youtube.asset_item_id}/thumbnail",
        f"/media/assets/{youtube.asset_item_id}/download",
        f"/media/assets/{youtube.asset_item_id}/download/audio",
        f"/media/assets/{youtube.asset_item_id}/download/video",
        f"/media/assets/{link.asset_item_id}/screenshot",
    ]

    assert [client.get(url).status_code for url in urls] == [403] * len(urls)


async def test_youtube_download_media_denies_a_directory_link_that_leaves_the_upload_root(
    assets_auth_client, configure_upload_dirs, async_db_test, tmp_path
):
    tree = build_upload_tree(tmp_path)
    link_directory(tree.outside_directory, tree.root / "assets" / "linked")

    response = await _get_public_download(
        assets_auth_client, async_db_test, "assets/linked/secret.mp4"
    )

    assert response.status_code == 403


async def test_youtube_download_media_denies_a_file_symlink_that_leaves_the_upload_root(
    assets_auth_client, configure_upload_dirs, async_db_test, tmp_path
):
    tree = build_upload_tree(tmp_path)
    link_file(tree.outside, tree.root / "assets" / "youtube" / "linked.mp4")

    response = await _get_public_download(
        assets_auth_client, async_db_test, "assets/youtube/linked.mp4"
    )

    assert response.status_code == 403


async def test_youtube_download_media_follows_a_directory_link_that_stays_inside(
    assets_auth_client, configure_upload_dirs, async_db_test, tmp_path
):
    tree = build_upload_tree(tmp_path)
    link_directory(tree.inside.parent, tree.root / "assets" / "alias")

    response = await _get_public_download(
        assets_auth_client, async_db_test, "assets/alias/inside.mp4"
    )

    assert response.status_code == 200
    assert response.content == b"inside"


@pytest.mark.parametrize("stored_path", STORED_PATHS_OF_THE_INSIDE_FILE)
async def test_youtube_download_media_serves_the_same_paths_under_a_linked_upload_root(
    assets_auth_client,
    configure_upload_dirs,
    async_db_test,
    tmp_path,
    monkeypatch,
    stored_path,
):
    tree = build_upload_tree(tmp_path)
    linked_root = tmp_path / "linked_uploads"
    link_directory(tree.root, linked_root)
    monkeypatch.setattr(fast_domain_config.files, "upload_path", str(linked_root))

    response = await _get_public_download(
        assets_auth_client, async_db_test, stored_path(tree)
    )

    assert response.status_code == 200
    assert response.content == b"inside"


@pytest.mark.parametrize("stored_path", STORED_PATHS_OUTSIDE_THE_ROOT)
async def test_youtube_download_media_denies_the_same_paths_under_a_linked_upload_root(
    assets_auth_client,
    configure_upload_dirs,
    async_db_test,
    tmp_path,
    monkeypatch,
    stored_path,
):
    tree = build_upload_tree(tmp_path)
    linked_root = tmp_path / "linked_uploads"
    link_directory(tree.root, linked_root)
    monkeypatch.setattr(fast_domain_config.files, "upload_path", str(linked_root))

    response = await _get_public_download(
        assets_auth_client, async_db_test, stored_path(tree)
    )

    assert response.status_code == 403


async def test_youtube_download_media_accepts_a_relative_upload_path(
    assets_auth_client, configure_upload_dirs, async_db_test, tmp_path, monkeypatch
):
    build_upload_tree(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(fast_domain_config.files, "upload_path", "uploads")
    client = assets_auth_client

    served = await _get_public_download(
        client, async_db_test, "assets/youtube/inside.mp4", title="relative-inside"
    )
    denied = await _get_public_download(
        client, async_db_test, "../outside.mp4", title="relative-outside"
    )

    assert served.status_code == 200
    assert served.content == b"inside"
    assert denied.status_code == 403


@WINDOWS_ONLY
async def test_youtube_download_media_joins_the_stored_path_onto_the_resolved_upload_root(
    assets_auth_client, configure_upload_dirs, async_db_test, tmp_path, monkeypatch
):
    # The stored path is joined onto the upload root after its links are followed,
    # so a path that climbs out of a linked root is judged from the real directory.
    # This records how the join works today, so that a change of it is noticed.
    # Which base the stored path is joined onto is not a requirement.
    tree = build_upload_tree(tmp_path)
    (tmp_path / "links").mkdir()
    linked_root = tmp_path / "links" / "linked_uploads"
    link_directory(tree.root, linked_root)
    monkeypatch.setattr(fast_domain_config.files, "upload_path", str(linked_root))
    client = assets_auth_client

    served = await _get_public_download(
        client,
        async_db_test,
        "../uploads/assets/youtube/inside.mp4",
        title="climbs-from-the-real-root",
    )
    denied = await _get_public_download(
        client,
        async_db_test,
        "../linked_uploads/assets/youtube/inside.mp4",
        title="climbs-from-the-link",
    )

    assert served.status_code == 200
    assert served.content == b"inside"
    assert denied.status_code == 403

    # A drive-relative path is joined onto a relative upload path once it is resolved.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(fast_domain_config.files, "upload_path", "uploads")
    drive_relative = await _get_public_download(
        client,
        async_db_test,
        f"{tree.root.drive}assets\\youtube\\inside.mp4",
        title="drive-relative",
    )

    assert drive_relative.status_code == 200
    assert drive_relative.content == b"inside"


# Route suffix -> (asset type the route serves, 404 detail for another type,
# 404 detail for that type without the stored file).
_MEDIA_ROUTES = {
    "": ("image", "Asset media not found", "Asset media not found"),
    "/thumbnail": ("youtube", "Asset not found", "Thumbnail not found"),
    "/download": ("youtube", "Asset not found", "Download not found"),
    "/download/audio": ("youtube", "Asset not found", "Download not found"),
    "/download/video": ("youtube", "Asset not found", "Download not found"),
    "/screenshot": ("link", "Asset not found", "Screenshot not found"),
}


def _write_probe_file(upload_root: Path, relative_path: str) -> str:
    file_path = upload_root / relative_path
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_bytes(b"media")
    return relative_path


async def _create_media_probe_assets(
    async_db_test,
    upload_root: Path,
    visibility: AssetVisibility,
    *,
    deleted_at: datetime | None = None,
) -> dict[str, int]:
    """Create one asset per route type, each with and without its stored files."""
    tag = f"{visibility.value}-{'deleted' if deleted_at else 'live'}"
    common = {"visibility": visibility, "deleted_at": deleted_at}
    image_file_asset = make_test_asset_item(
        title=f"probe-image-file-{tag}",
        type=AssetType.IMAGE,
        storage_path=_write_probe_file(upload_root, f"assets/probe/{tag}-image.png"),
        size_bytes=5,
        note="",
        meta={},
        **common,
    )
    image_empty_asset = make_test_asset_item(
        title=f"probe-image-empty-{tag}",
        type=AssetType.IMAGE,
        storage_path="",
        size_bytes=0,
        note="",
        meta={},
        **common,
    )
    async_db_test.add_all([image_file_asset, image_empty_asset])
    youtube_file = await persist_youtube_asset(
        async_db_test,
        title=f"probe-youtube-file-{tag}",
        video_id=f"probe-yt-file-{tag}",
        asset_fields=common,
        youtube_fields={
            "thumbnail_storage_path": _write_probe_file(
                upload_root, f"assets/probe/{tag}-thumb.png"
            ),
            "download_storage_path": _write_probe_file(
                upload_root, f"assets/probe/{tag}-download.mp4"
            ),
            "download_audio_storage_path": _write_probe_file(
                upload_root, f"assets/probe/{tag}-download.m4a"
            ),
            "download_video_storage_path": _write_probe_file(
                upload_root, f"assets/probe/{tag}-download-video.mp4"
            ),
        },
    )
    youtube_empty = await persist_youtube_asset(
        async_db_test,
        title=f"probe-youtube-empty-{tag}",
        video_id=f"probe-yt-empty-{tag}",
        asset_fields=common,
    )
    link_file = await persist_link_asset(
        async_db_test,
        title=f"probe-link-file-{tag}",
        url=f"https://example.com/probe-file-{tag}",
        asset_fields=common,
        link_fields={
            "screenshot_storage_path": _write_probe_file(
                upload_root, f"assets/probe/{tag}-screen.png"
            )
        },
    )
    link_empty = await persist_link_asset(
        async_db_test,
        title=f"probe-link-empty-{tag}",
        url=f"https://example.com/probe-empty-{tag}",
        asset_fields=common,
    )
    await async_db_test.flush()
    asset_ids = {
        "image_file": image_file_asset.id,
        "image_empty": image_empty_asset.id,
        "youtube_file": youtube_file.asset_item_id,
        "youtube_empty": youtube_empty.asset_item_id,
        "link_file": link_file.asset_item_id,
        "link_empty": link_empty.asset_item_id,
    }
    await async_db_test.commit()
    return asset_ids


async def _bearer_headers(async_db_test, *, role: str) -> dict[str, str]:
    """Insert a user with ``role`` directly and return its Bearer header.

    ``create_test_user_with_role`` cannot create a non-default role inside an
    async test, so mint the token the way the tenant-mount media test does.
    """
    user = User(
        email=f"media-probe-{role}@example.com",
        hashed_password="hashed",
        role=role,
        tenant=fast_domain_config.auth.tenant,
        display_name="Media Probe",
    )
    async_db_test.add(user)
    await async_db_test.commit()
    return {"Authorization": f"Bearer {await get_jwt_strategy().write_token(user)}"}


def _probe_media_routes(
    client: TestClient,
    asset_ids: dict[str, int],
    headers: dict[str, str] | None = None,
) -> dict[tuple[str, str], tuple[int, str | None]]:
    """Request every media route for every probe asset; map to (status, detail)."""
    outcomes = {}
    for suffix in _MEDIA_ROUTES:
        for asset_key, asset_id in asset_ids.items():
            response = client.get(f"/media/assets/{asset_id}{suffix}", headers=headers)
            detail = response.json().get("detail") if response.status_code == 404 else None
            outcomes[(suffix, asset_key)] = (response.status_code, detail)
    return outcomes


def _expected_authorized_outcomes(
    asset_ids: dict[str, int],
) -> dict[tuple[str, str], tuple[int, str | None]]:
    expected = {}
    for suffix, (route_type, mismatch_detail, empty_detail) in _MEDIA_ROUTES.items():
        for asset_key in asset_ids:
            asset_type, _, stored_files = asset_key.partition("_")
            if asset_type != route_type:
                expected[(suffix, asset_key)] = (404, mismatch_detail)
            elif stored_files == "empty":
                expected[(suffix, asset_key)] = (404, empty_detail)
            else:
                expected[(suffix, asset_key)] = (200, None)
    return expected


@pytest.mark.parametrize(
    "visibility", [AssetVisibility.AUTHENTICATED, AssetVisibility.ADMIN]
)
async def test_media_routes_deny_before_revealing_type_or_stored_files(
    assets_auth_client,
    configure_upload_dirs,
    async_db_test,
    visibility,
):
    client = assets_auth_client
    asset_ids = await _create_media_probe_assets(
        async_db_test, configure_upload_dirs, visibility
    )

    client.cookies.clear()
    anonymous = _probe_media_routes(client, asset_ids)
    assert anonymous == {key: (401, None) for key in anonymous}

    if visibility == AssetVisibility.ADMIN:
        user_headers = await _bearer_headers(async_db_test, role="user")
        non_admin = _probe_media_routes(client, asset_ids, user_headers)
        assert non_admin == {key: (403, None) for key in non_admin}


@pytest.mark.parametrize(
    ("visibility", "caller_role"),
    [
        (AssetVisibility.PUBLIC, None),
        (AssetVisibility.AUTHENTICATED, "user"),
        (AssetVisibility.ADMIN, "admin"),
    ],
)
async def test_media_routes_return_specific_not_found_to_authorized_callers(
    assets_auth_client,
    configure_upload_dirs,
    async_db_test,
    visibility,
    caller_role,
):
    client = assets_auth_client
    asset_ids = await _create_media_probe_assets(
        async_db_test, configure_upload_dirs, visibility
    )

    client.cookies.clear()
    headers = (
        await _bearer_headers(async_db_test, role=caller_role) if caller_role else None
    )

    assert _probe_media_routes(
        client, asset_ids, headers
    ) == _expected_authorized_outcomes(asset_ids)


async def test_media_routes_return_404_for_missing_and_soft_deleted_assets(
    assets_auth_client,
    configure_upload_dirs,
    async_db_test,
):
    client = assets_auth_client
    deleted_ids = await _create_media_probe_assets(
        async_db_test,
        configure_upload_dirs,
        AssetVisibility.AUTHENTICATED,
        deleted_at=datetime.now(timezone.utc),
    )
    missing_ids = {"missing": max(deleted_ids.values()) + 1000}

    client.cookies.clear()
    outcomes = _probe_media_routes(client, {**deleted_ids, **missing_ids})

    assert {status for status, _ in outcomes.values()} == {404}
