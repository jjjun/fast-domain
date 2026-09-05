from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fast_domain.testing import authenticated_request, create_test_user_with_role


@pytest.fixture
def info_auth_client(auth_client_factory, async_db_test, monkeypatch) -> TestClient:
    from repom.database import get_async_db_session

    from fast_domain.auth.api.routes import create_auth_router
    from fast_domain.config import config
    from fast_domain.info.api.routes import router as info_router

    monkeypatch.setattr(config.auth, "allow_user_registration", True)
    app = FastAPI()
    app.include_router(create_auth_router())
    app.include_router(info_router)

    async def override_get_async_db_session():
        yield async_db_test

    app.dependency_overrides[get_async_db_session] = override_get_async_db_session
    return auth_client_factory(app)


def test_info_requires_admin_authentication(info_auth_client: TestClient):
    response = info_auth_client.get("/info")
    assert response.status_code == 401

    fd_response = info_auth_client.get("/info/fds")
    assert fd_response.status_code == 401


def test_info_forbids_non_admin_user(info_auth_client: TestClient):
    user_auth = create_test_user_with_role(
        info_auth_client,
        email="info-user@example.com",
        role="user",
    )

    response = authenticated_request(
        info_auth_client,
        "GET",
        "/info",
        user_auth["access_token"],
    )
    assert response.status_code == 403

    fd_response = authenticated_request(
        info_auth_client,
        "GET",
        "/info/fds",
        user_auth["access_token"],
    )
    assert fd_response.status_code == 403


def test_info_allows_admin_user(info_auth_client: TestClient):
    admin_auth = create_test_user_with_role(
        info_auth_client,
        email="info-admin@example.com",
        role="admin",
    )

    response = authenticated_request(
        info_auth_client,
        "GET",
        "/info",
        admin_auth["access_token"],
    )
    assert response.status_code == 200

    fd_response = authenticated_request(
        info_auth_client,
        "GET",
        "/info/fds",
        admin_auth["access_token"],
    )
    assert fd_response.status_code == 200
