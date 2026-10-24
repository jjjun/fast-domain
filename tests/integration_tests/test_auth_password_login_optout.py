"""Integration tests for per-mount password login opt-out and non-blocking login."""

import asyncio
import threading
from unittest.mock import Mock

import httpx
from fastapi import APIRouter
from pwdlib.exceptions import UnknownHashError

from fast_domain.auth.config import TenantMount
from fast_domain.auth.manager import get_password_helper
from fast_domain.testing import create_test_user_with_role
from tests.support.auth import build_auth_app

PASSWORD = "SamePassword123"


def _optout_client(auth_client_factory, test_config):
    """Default mount and tenant ``b`` log in with a password; tenant ``a`` is Google-only."""
    test_config.auth.enable = True
    test_config.auth.allow_user_registration = True
    test_config.auth.allow_user_registration_in_production = True
    test_config.auth.tenant_mounts = [
        TenantMount(tenant="a", base_path="/a/auth", allow_password_login=False),
        TenantMount(
            tenant="b",
            base_path="/b/auth",
            allow_user_registration=True,
            allow_user_registration_in_production=True,
        ),
    ]
    app = build_auth_app()
    return app, auth_client_factory(app, tenant_mounts=test_config.auth.tenant_mounts)


def test_password_login_disabled_mount_returns_404_before_any_hashing(
    auth_client_factory, test_config, monkeypatch
):
    app, client = _optout_client(auth_client_factory, test_config)
    create_test_user_with_role(client, email="a-user@example.com", password=PASSWORD, tenant="a")
    helper = get_password_helper()
    hash_mock = Mock(side_effect=helper.hash)
    verify_mock = Mock(side_effect=helper.verify_and_update)
    monkeypatch.setattr(helper, "hash", hash_mock)
    monkeypatch.setattr(helper, "verify_and_update", verify_mock)

    for email in ("a-user@example.com", "nobody@example.com"):
        response = client.post("/a/auth/login", data={"username": email, "password": PASSWORD})
        assert response.status_code == 404

    hash_mock.assert_not_called()
    verify_mock.assert_not_called()
    assert "/a/auth/login" not in app.openapi()["paths"]


def test_password_login_disabled_mount_keeps_logout_and_session_routes(
    auth_client_factory, test_config
):
    _, client = _optout_client(auth_client_factory, test_config)
    a_auth = create_test_user_with_role(
        client, email="a-session@example.com", password=PASSWORD, tenant="a"
    )
    assert a_auth["access_token"] is None
    default_auth = create_test_user_with_role(
        client, email="default-session@example.com", password=PASSWORD
    )

    assert client.post("/a/auth/logout").status_code == 200
    assert client.post("/a/auth/logout-all").status_code == 401
    assert client.get("/a/auth/csrf").status_code == 401
    assert client.get("/a/auth/me").status_code == 401
    assert default_auth["access_token"]


def test_other_mounts_still_log_in_with_a_password(auth_client_factory, test_config):
    _, client = _optout_client(auth_client_factory, test_config)
    create_test_user_with_role(client, email="shared@example.com", password=PASSWORD)
    create_test_user_with_role(client, email="shared@example.com", password=PASSWORD, tenant="b")

    default_login = client.post(
        "/auth/login", data={"username": "shared@example.com", "password": PASSWORD}
    )
    b_login = client.post(
        "/b/auth/login", data={"username": "shared@example.com", "password": PASSWORD}
    )

    assert default_login.status_code == 200
    assert b_login.status_code == 200


def test_default_mount_can_disable_password_login(auth_client_factory, test_config):
    test_config.auth.enable = True
    test_config.auth.allow_password_login = False
    app = build_auth_app()
    client = auth_client_factory(app)

    response = client.post(
        "/auth/login", data={"username": "nobody@example.com", "password": PASSWORD}
    )

    assert response.status_code == 404
    assert client.post("/auth/logout").status_code == 200


def test_login_error_responses_are_unchanged(auth_client_factory, test_config):
    _, client = _optout_client(auth_client_factory, test_config)
    create_test_user_with_role(client, email="creds@example.com", password=PASSWORD)

    unknown_email = client.post(
        "/auth/login", data={"username": "nobody@example.com", "password": PASSWORD}
    )
    wrong_password = client.post(
        "/auth/login", data={"username": "creds@example.com", "password": "wrong-password"}
    )
    correct = client.post(
        "/auth/login", data={"username": "creds@example.com", "password": PASSWORD}
    )

    assert unknown_email.status_code == 400
    assert unknown_email.json()["detail"] == "LOGIN_BAD_CREDENTIALS"
    assert wrong_password.status_code == 400
    assert wrong_password.json()["detail"] == "LOGIN_BAD_CREDENTIALS"
    assert correct.status_code == 200
    assert correct.json()["token_type"] == "bearer"


def test_login_with_unsupported_hash_format_is_bad_credentials(
    auth_client_factory, test_config, monkeypatch
):
    _, client = _optout_client(auth_client_factory, test_config)
    create_test_user_with_role(client, email="legacy@example.com", password=PASSWORD)

    def unknown_hash(password, hashed_password):
        raise UnknownHashError("Unsupported hash format")

    monkeypatch.setattr(get_password_helper(), "verify_and_update", unknown_hash)

    response = client.post(
        "/auth/login", data={"username": "legacy@example.com", "password": PASSWORD}
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "LOGIN_BAD_CREDENTIALS"


async def test_slow_password_hash_does_not_block_other_routes(
    auth_client_factory, test_config, test_user, monkeypatch
):
    test_config.auth.enable = True
    router = APIRouter()

    @router.get("/ping")
    async def ping():
        return {"ok": True}

    app = build_auth_app(extra_routers=[router])
    auth_client_factory(app)
    helper = get_password_helper()
    real_verify_and_update = helper.verify_and_update
    hashing_started = threading.Event()
    release_hash = threading.Event()

    def slow_verify_and_update(password, hashed_password):
        hashing_started.set()
        release_hash.wait(timeout=5)
        return real_verify_and_update(password, hashed_password)

    monkeypatch.setattr(helper, "verify_and_update", slow_verify_and_update)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        login_task = asyncio.create_task(
            client.post(
                "/auth/login",
                data={"username": test_user.email, "password": "testpass123"},
            )
        )
        try:
            assert await asyncio.to_thread(hashing_started.wait, 5)
            ping_response = await client.get("/ping")
            login_finished_during_hash = login_task.done()
        finally:
            release_hash.set()
        login_response = await login_task

    assert ping_response.status_code == 200
    assert not login_finished_during_hash
    assert login_response.status_code == 200
