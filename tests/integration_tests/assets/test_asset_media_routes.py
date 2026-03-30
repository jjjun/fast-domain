from __future__ import annotations

from io import BytesIO

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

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


def test_media_asset_public_allows_unauthenticated_cookie_access(
    auth_client_factory,
    configure_upload_dirs,
):
    from fast_domain.assets.api.routes import media_router, router as assets_router
    from fast_domain.auth.api.routes import create_auth_router

    app = FastAPI()
    app.include_router(create_auth_router())
    app.include_router(assets_router)
    app.include_router(media_router)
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
    assert response.content


def test_media_asset_authenticated_requires_logged_in_cookie(
    auth_client_factory,
    configure_upload_dirs,
):
    from fast_domain.assets.api.routes import media_router, router as assets_router
    from fast_domain.auth.api.routes import create_auth_router

    app = FastAPI()
    app.include_router(create_auth_router())
    app.include_router(assets_router)
    app.include_router(media_router)
    client = auth_client_factory(app)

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


def test_media_asset_admin_forbids_non_admin_cookie(
    auth_client_factory,
    configure_upload_dirs,
):
    from fast_domain.assets.api.routes import media_router, router as assets_router
    from fast_domain.auth.api.routes import create_auth_router

    app = FastAPI()
    app.include_router(create_auth_router())
    app.include_router(assets_router)
    app.include_router(media_router)
    client = auth_client_factory(app)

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
