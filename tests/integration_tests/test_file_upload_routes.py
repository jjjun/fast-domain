from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fast_domain.testing import authenticated_request, create_test_user_with_role

PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"


@pytest.fixture
def files_auth_client(auth_client_factory, tmp_path, monkeypatch) -> tuple[TestClient, object]:
    from fastapi import FastAPI

    from fast_domain.auth.api.routes import create_auth_router
    from fast_domain.config import config
    from fast_domain.files.api.routes import router as files_router

    monkeypatch.setattr(config.auth, "allow_user_registration", True)
    uploads_root = tmp_path / "uploads"
    monkeypatch.setattr(config.files, "upload_path", str(uploads_root))
    monkeypatch.setattr(config.files, "upload_file_path", None)
    monkeypatch.setattr(config.files, "upload_asset_path", None)
    monkeypatch.setattr(config.files, "default_group", "anime")

    app = FastAPI()
    app.include_router(create_auth_router())
    app.include_router(files_router)
    client = auth_client_factory(app)
    return client, uploads_root


def test_file_upload_route_requires_admin_authentication(files_auth_client):
    client, _ = files_auth_client
    response = client.post(
        "/files/upload",
        files={"file": ("poster.png", PNG_BYTES, "image/png")},
        data={"group": "anime"},
    )
    assert response.status_code == 401


def test_file_upload_route_forbids_non_admin_user(files_auth_client):
    client, _ = files_auth_client
    user_auth = create_test_user_with_role(
        client,
        email="files-user@example.com",
        role="user",
    )

    response = authenticated_request(
        client,
        "POST",
        "/files/upload",
        user_auth["access_token"],
        files={"file": ("poster.png", PNG_BYTES, "image/png")},
        data={"group": "anime"},
    )
    assert response.status_code == 403


def test_file_upload_route_stores_under_files_group_for_admin(files_auth_client):
    client, uploads_root = files_auth_client
    admin_auth = create_test_user_with_role(
        client,
        email="files-admin@example.com",
        role="admin",
    )

    response = authenticated_request(
        client,
        "POST",
        "/files/upload",
        admin_auth["access_token"],
        files={"file": ("poster.png", PNG_BYTES, "image/png")},
        data={"group": "anime"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["relative_path"].startswith("files/anime/")
    stored_path = uploads_root / payload["relative_path"]
    assert stored_path.exists()


def test_file_upload_route_uses_default_group_when_omitted(files_auth_client):
    client, uploads_root = files_auth_client
    admin_auth = create_test_user_with_role(
        client,
        email="files-default-group-admin@example.com",
        role="admin",
    )

    response = authenticated_request(
        client,
        "POST",
        "/files/upload",
        admin_auth["access_token"],
        files={"file": ("poster.png", PNG_BYTES, "image/png")},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["relative_path"].startswith("files/anime/")
    stored_path = uploads_root / payload["relative_path"]
    assert stored_path.exists()
