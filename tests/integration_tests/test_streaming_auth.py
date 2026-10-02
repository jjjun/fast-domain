"""Integration tests for stream-safe auth resolution."""

from __future__ import annotations

import threading

import anyio
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from repom.database import _db_manager, get_reusable_sync_session
from sqlalchemy import delete, text

from fast_domain.auth.models import User, UserRole
from fast_domain.auth.streaming import resolve_stream_auth_user
from fast_domain.sse import SSEEvent, sse_response
from fast_domain.testing import create_test_user_with_role, get_auth_headers
from tests.factories import UserFactory


@pytest.fixture(scope="module")
def stream_auth_app():
    from copy import deepcopy

    from fast_domain.auth.api.routes import create_auth_router
    from fast_domain.config import config

    original_auth = deepcopy(config.auth)
    config.auth.enable = True
    config.auth.allow_user_registration = True
    app = FastAPI()
    try:
        app.include_router(create_auth_router())
    finally:
        config.auth = original_auth

    @app.get("/stream/admin")
    async def stream_admin(request: Request):
        user = await resolve_stream_auth_user(
            request,
            required_role=UserRole.ADMIN,
        )

        async def body():
            yield f"data: {user.email}\n\n"

        return StreamingResponse(body(), media_type="text/event-stream")

    @app.get("/stream/admin-sse")
    async def stream_admin_sse(request: Request):
        user = await resolve_stream_auth_user(
            request,
            required_role=UserRole.ADMIN,
        )

        async def events():
            yield SSEEvent(data=user.email)

        return sse_response(events())

    return app


@pytest.fixture
def stream_auth_client(auth_client_factory, stream_auth_app) -> TestClient:
    return auth_client_factory(stream_auth_app)


def test_stream_auth_rejects_unauthenticated(stream_auth_client: TestClient):
    response = stream_auth_client.get("/stream/admin")
    assert response.status_code == 401
    assert response.json()["detail"] == "Authentication required"


def test_stream_auth_forbids_non_admin_user(stream_auth_client: TestClient):
    user_auth = create_test_user_with_role(
        stream_auth_client,
        email="stream-user@example.com",
        role="user",
    )

    response = stream_auth_client.get(
        "/stream/admin",
        headers=get_auth_headers(user_auth["access_token"]),
    )

    assert response.status_code == 403
    assert response.json()["detail"] == (
        f"Insufficient permissions. Required role: {UserRole.ADMIN}"
    )


def test_stream_auth_allows_admin_bearer(stream_auth_client: TestClient):
    admin_auth = create_test_user_with_role(
        stream_auth_client,
        email="stream-admin@example.com",
        role="admin",
    )

    response = stream_auth_client.get(
        "/stream/admin",
        headers=get_auth_headers(admin_auth["access_token"]),
    )

    assert response.status_code == 200
    assert response.text == "data: stream-admin@example.com\n\n"


def test_stream_auth_allows_admin_cookie(stream_auth_client: TestClient):
    create_test_user_with_role(
        stream_auth_client,
        email="stream-cookie-admin@example.com",
        role="admin",
    )

    response = stream_auth_client.get("/stream/admin")

    assert response.status_code == 200
    assert response.text == "data: stream-cookie-admin@example.com\n\n"


def test_stream_auth_sse_response_allows_admin_bearer(stream_auth_client: TestClient):
    admin_auth = create_test_user_with_role(
        stream_auth_client,
        email="stream-sse-admin@example.com",
        role="admin",
    )

    response = stream_auth_client.get(
        "/stream/admin-sse",
        headers=get_auth_headers(admin_auth["access_token"]),
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["connection"] == "keep-alive"
    assert response.headers["x-accel-buffering"] == "no"
    assert response.text == "data: stream-sse-admin@example.com\nretry: 3000\n\n"


def test_stream_auth_leaves_no_idle_postgres_auth_transaction():
    engine = _db_manager.get_sync_engine()
    if engine.dialect.name != "postgresql":
        pytest.skip("pg_stat_activity regression check requires PostgreSQL")

    email = "stream-idle-admin@example.com"
    password = "adminpass123"
    admin = UserFactory.with_password(password, email=email, role="admin")

    with _db_manager.get_sync_transaction() as session:
        session.execute(delete(User).where(User.email == email))
        session.add(admin)

    stop_stream = threading.Event()

    app = FastAPI()
    from fast_domain.auth.api.routes import create_auth_router

    app.include_router(create_auth_router())

    @app.get("/stream/held")
    async def stream_held(request: Request):
        user = await resolve_stream_auth_user(request, required_role="admin")

        async def events():
            yield SSEEvent(data=user.email)
            while not stop_stream.is_set():
                await anyio.sleep(0.05)

        return sse_response(events())

    client = TestClient(app)

    login_response = client.post(
        "/auth/login",
        data={"username": email, "password": password},
    )
    assert login_response.status_code == 200
    token = login_response.json()["access_token"]

    try:
        with client.stream(
            "GET",
            "/stream/held",
            headers=get_auth_headers(token),
        ) as response:
            assert response.status_code == 200
            first_chunk = next(response.iter_text())
            assert first_chunk == f"data: {email}\nretry: 3000\n\n"

            with get_reusable_sync_session() as session:
                idle_count = session.execute(
                    text(
                        """
                        SELECT count(*)
                        FROM pg_stat_activity
                        WHERE datname = current_database()
                          AND pid <> pg_backend_pid()
                          AND state = 'idle in transaction'
                          AND query ILIKE '%auth_users%'
                        """
                    )
                ).scalar_one()

            assert idle_count == 0
    finally:
        stop_stream.set()
