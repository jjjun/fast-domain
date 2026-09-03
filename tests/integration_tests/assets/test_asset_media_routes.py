from __future__ import annotations

from io import BytesIO

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from fast_domain.assets.models.asset_item import (
    AssetItemModel,
    AssetType,
    AssetVisibility,
)
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel
from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    YoutubeDownloadStatus,
)
from fast_domain.testing import authenticated_request, create_test_user_with_role


def _build_png_bytes(color: str = "red") -> BytesIO:
    image = Image.new("RGB", (32, 32), color=color)
    image_bytes = BytesIO()
    image.save(image_bytes, format="PNG")
    image_bytes.seek(0)
    return image_bytes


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
        files={"file": ("poster.png", _build_png_bytes(color), "image/png")},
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
    asset = AssetItemModel(
        title=title,
        type=AssetType.YOUTUBE,
        identity_type="youtube_video_id",
        identity_key=f"{title}-id",
        meta={},
        storage_path="",
        size_bytes=0,
        note="",
        visibility=visibility,
    )
    async_db_test.add(asset)
    await async_db_test.flush()
    async_db_test.add(
        AssetItemYoutubeModel(
            asset_item_id=asset.id,
            video_id="abc123xyz00",
            youtube_url="https://www.youtube.com/watch?v=abc123xyz00",
            channel_name="Test",
            duration_ms=1000,
            thumbnail_url="",
            download_requested=True,
            download_status=YoutubeDownloadStatus.DOWNLOADED,
            download_storage_path=storage_path,
            download_size_bytes=5,
        )
    )
    await async_db_test.commit()
    return asset.id


async def _create_youtube_thumbnail_asset(
    async_db_test,
    *,
    title: str,
    visibility: AssetVisibility,
    storage_path: str,
) -> int:
    asset = AssetItemModel(
        title=title,
        type=AssetType.YOUTUBE,
        identity_type="youtube_video_id",
        identity_key=f"{title}-id",
        meta={},
        storage_path="",
        size_bytes=0,
        note="",
        visibility=visibility,
    )
    async_db_test.add(asset)
    await async_db_test.flush()
    async_db_test.add(
        AssetItemYoutubeModel(
            asset_item_id=asset.id,
            video_id="abc123xyz00",
            youtube_url="https://www.youtube.com/watch?v=abc123xyz00",
            channel_name="Test",
            duration_ms=1000,
            thumbnail_url="",
            thumbnail_storage_path=storage_path,
        )
    )
    await async_db_test.commit()
    return asset.id


async def _create_link_screenshot_asset(
    async_db_test,
    *,
    title: str,
    visibility: AssetVisibility,
    storage_path: str,
) -> int:
    asset = AssetItemModel(
        title=title,
        type=AssetType.LINK,
        identity_type="url",
        identity_key=f"https://example.com/{title}",
        meta={},
        storage_path="",
        size_bytes=0,
        note="",
        visibility=visibility,
    )
    async_db_test.add(asset)
    await async_db_test.flush()
    async_db_test.add(
        AssetItemLinkModel(
            asset_item_id=asset.id,
            url=f"https://example.com/{title}",
            link_type="official_site",
            site_name="Example",
            description="",
            screenshot_storage_path=storage_path,
        )
    )
    await async_db_test.commit()
    return asset.id


def test_media_asset_public_allows_unauthenticated_cookie_access(
    auth_client_factory,
    configure_upload_dirs,
):
    from fast_domain.assets.api import ROUTERS
    from fast_domain.auth.api.routes import create_auth_router

    app = FastAPI()
    app.include_router(create_auth_router())
    for router in ROUTERS:
        app.include_router(router)
    client = auth_client_factory(app)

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
    assert response.content


def test_media_asset_honors_conditional_and_range_requests(
    auth_client_factory,
    configure_upload_dirs,
):
    from fast_domain.assets.api import ROUTERS
    from fast_domain.auth.api.routes import create_auth_router

    app = FastAPI()
    app.include_router(create_auth_router())
    for router in ROUTERS:
        app.include_router(router)
    client = auth_client_factory(app)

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
    auth_client_factory,
    configure_upload_dirs,
    test_config,
):
    from fast_domain.assets.api import ROUTERS
    from fast_domain.auth.api.routes import create_auth_router

    test_config.auth.enable = True
    test_config.auth.allow_user_registration = True
    app = FastAPI()
    app.include_router(create_auth_router())
    for router in ROUTERS:
        app.include_router(router)
    client = auth_client_factory(app, auth_config={"allow_user_registration": True})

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
    auth_client_factory,
    configure_upload_dirs,
    test_config,
):
    from fast_domain.assets.api import ROUTERS
    from fast_domain.auth.api.routes import create_auth_router

    test_config.auth.enable = True
    test_config.auth.allow_user_registration = True
    app = FastAPI()
    app.include_router(create_auth_router())
    for router in ROUTERS:
        app.include_router(router)
    client = auth_client_factory(app, auth_config={"allow_user_registration": True})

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
    auth_client_factory,
    configure_upload_dirs,
    async_db_test,
    test_config,
):
    from fast_domain.assets.api import ROUTERS
    from fast_domain.auth.api.routes import create_auth_router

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

    test_config.auth.enable = True
    test_config.auth.allow_user_registration = True
    app = FastAPI()
    app.include_router(create_auth_router())
    for router in ROUTERS:
        app.include_router(router)
    client = auth_client_factory(app, auth_config={"allow_user_registration": True})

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
    auth_client_factory,
    configure_upload_dirs,
    async_db_test,
):
    from fast_domain.assets.api import ROUTERS
    from fast_domain.auth.api.routes import create_auth_router

    screenshot_path = configure_upload_dirs / "assets" / "link" / "screen.png"
    screenshot_path.parent.mkdir(parents=True, exist_ok=True)
    screenshot_path.write_bytes(b"original screenshot")
    screenshot_id = await _create_link_screenshot_asset(
        async_db_test,
        title="link-screen-cache-safety",
        visibility=AssetVisibility.PUBLIC,
        storage_path="assets/link/screen.png",
    )
    app = FastAPI()
    app.include_router(create_auth_router())
    for router in ROUTERS:
        app.include_router(router)
    client = auth_client_factory(app)

    initial_response = client.get(f"/media/assets/{screenshot_id}/screenshot")
    assert initial_response.status_code == 200

    screenshot_path.write_bytes(b"updated screenshot with a different size")
    updated_response = client.get(
        f"/media/assets/{screenshot_id}/screenshot",
        headers={"If-None-Match": initial_response.headers["etag"]},
    )
    assert updated_response.status_code == 200
    assert updated_response.content == b"updated screenshot with a different size"


async def test_youtube_download_media_public_allows_file_download(
    auth_client_factory,
    configure_upload_dirs,
    async_db_test,
):
    from fast_domain.assets.api import ROUTERS
    from fast_domain.auth.api.routes import create_auth_router

    download_path = configure_upload_dirs / "assets" / "youtube" / "download.mp4"
    download_path.parent.mkdir(parents=True, exist_ok=True)
    download_path.write_bytes(b"video")

    app = FastAPI()
    app.include_router(create_auth_router())
    for router in ROUTERS:
        app.include_router(router)
    client = auth_client_factory(app)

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
    auth_client_factory,
    configure_upload_dirs,
    async_db_test,
):
    from fast_domain.assets.api import ROUTERS
    from fast_domain.auth.api.routes import create_auth_router

    outside_path = configure_upload_dirs.parent / "outside.mp4"
    outside_path.write_bytes(b"video")

    app = FastAPI()
    app.include_router(create_auth_router())
    for router in ROUTERS:
        app.include_router(router)
    client = auth_client_factory(app)

    item_id = await _create_youtube_download_asset(
        async_db_test,
        title="yt-download-escape",
        visibility=AssetVisibility.PUBLIC,
        storage_path="../outside.mp4",
    )

    client.cookies.clear()
    response = client.get(f"/media/assets/{item_id}/download")

    assert response.status_code == 403
