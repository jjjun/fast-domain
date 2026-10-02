from __future__ import annotations

from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from fast_domain.testing import authenticated_request, create_test_user_with_role


def _build_png_bytes(color: str = "red") -> bytes:
    image = Image.new("RGB", (16, 16), color=color)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture
def assets_auth_client(auth_client_factory, assets_auth_test_app) -> TestClient:
    return auth_client_factory(
        assets_auth_test_app,
        auth_config={"allow_user_registration": True},
    )


@pytest.fixture(scope="module")
def assets_auth_test_app():
    from copy import deepcopy

    from fastapi import FastAPI

    from fast_domain.config import config

    original_auth = deepcopy(config.auth)
    original_assets_enable = config.assets.enable
    config.auth.enable = True
    config.auth.allow_user_registration = True
    config.assets.enable = True

    try:
        from fast_domain.assets.api import ROUTERS
        from fast_domain.auth.api.routes import create_auth_router

        app = FastAPI()
        app.include_router(create_auth_router())
        for router in ROUTERS:
            app.include_router(router)
        return app
    finally:
        config.auth = original_auth
        config.assets.enable = original_assets_enable


def test_asset_list_requires_admin_authentication(assets_auth_client: TestClient):
    response = assets_auth_client.get("/assets/items")
    assert response.status_code == 401


def test_asset_list_forbids_non_admin_user(assets_auth_client: TestClient):
    user_auth = create_test_user_with_role(
        assets_auth_client,
        email="assets-user@example.com",
        role="user",
    )

    response = authenticated_request(
        assets_auth_client,
        "GET",
        "/assets/items",
        user_auth["access_token"],
    )
    assert response.status_code == 403


def test_asset_list_allows_admin_user(assets_auth_client: TestClient):
    admin_auth = create_test_user_with_role(
        assets_auth_client,
        email="assets-admin@example.com",
        role="admin",
    )

    response = authenticated_request(
        assets_auth_client,
        "GET",
        "/assets/items",
        admin_auth["access_token"],
    )
    assert response.status_code == 200


def test_asset_sources_requires_admin_authentication(assets_auth_client: TestClient):
    response = assets_auth_client.get("/assets/sources")
    assert response.status_code == 401


def test_asset_sources_forbids_non_admin_user(assets_auth_client: TestClient):
    user_auth = create_test_user_with_role(
        assets_auth_client,
        email="assets-sources-user@example.com",
        role="user",
    )

    response = authenticated_request(
        assets_auth_client,
        "GET",
        "/assets/sources",
        user_auth["access_token"],
    )
    assert response.status_code == 403


def test_asset_sources_allows_admin_user(assets_auth_client: TestClient):
    admin_auth = create_test_user_with_role(
        assets_auth_client,
        email="assets-sources-admin@example.com",
        role="admin",
    )

    response = authenticated_request(
        assets_auth_client,
        "GET",
        "/assets/sources",
        admin_auth["access_token"],
    )
    assert response.status_code == 200


def test_asset_upload_forbids_non_admin_user(
    assets_auth_client: TestClient,
    configure_upload_dirs,
):
    user_auth = create_test_user_with_role(
        assets_auth_client,
        email="assets-uploader@example.com",
        role="user",
    )

    response = authenticated_request(
        assets_auth_client,
        "POST",
        "/assets/images",
        user_auth["access_token"],
        files={"file": ("cover.png", BytesIO(_build_png_bytes("blue")), "image/png")},
        data={"title": "Forbidden Upload", "width": 1, "height": 1, "meta": "{}"},
    )
    assert response.status_code == 403


def test_asset_upload_allows_admin_user(
    assets_auth_client: TestClient,
    configure_upload_dirs,
):
    admin_auth = create_test_user_with_role(
        assets_auth_client,
        email="assets-uploader-admin@example.com",
        role="admin",
    )

    response = authenticated_request(
        assets_auth_client,
        "POST",
        "/assets/images",
        admin_auth["access_token"],
        files={"file": ("cover.png", BytesIO(_build_png_bytes("green")), "image/png")},
        data={"title": "Allowed Upload", "width": 1, "height": 1, "meta": "{}"},
    )
    assert response.status_code == 200
