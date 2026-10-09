from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from fast_domain.assets.models.asset_item import (
    AssetVisibility,
)
from fast_domain.assets.models.asset_item_youtube import (
    YoutubeDownloadStatus,
)
from fast_domain.assets.services.asset_purge_service import AssetPurgeService
from fast_domain.testing import authenticated_request, create_test_user_with_role
from tests.fixtures.assets import persist_link_asset, persist_youtube_asset
from tests.fixtures.images import image_bytes, image_file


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
