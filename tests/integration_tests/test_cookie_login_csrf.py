"""Integration coverage for origin checks on cookie-establishing login routes."""

from __future__ import annotations

from unittest.mock import AsyncMock

import httpx
import pytest

from fast_domain.auth.config import GoogleSignupProfile
from fast_domain.auth.csrf import CSRF_HEADER_NAME
from fast_domain.testing import create_test_user_with_role, mock_google_token_endpoint
from tests.integration_tests._google_helpers import google_identity
from tests.support.auth import build_auth_app, two_tenant_mounts


def _auth_config(**overrides):
    return {
        "secret_key": "cookie-login-csrf-test-secret-with-32-bytes",
        "allow_user_registration": True,
        "csrf_trusted_origins": ["https://app.example.test"],
        "tenant_mounts": two_tenant_mounts(),
        "google_client_id": "google-client-id",
        "google_client_secret": "google-client-secret",
        "google_allowed_redirect_uris": ["https://app.example.test/callback"],
        "google_signup_profiles": [
            GoogleSignupProfile(path="/auth/google/id-token", allow_signup=True),
            GoogleSignupProfile(
                path="/a/auth/google/id-token",
                allow_signup=True,
                tenant="a",
            ),
        ],
        **overrides,
    }


def _client(auth_client_factory, **auth_overrides):
    from fast_domain import configure_middleware

    auth_config = _auth_config(**auth_overrides)
    app = build_auth_app(auth_config=auth_config, middleware=configure_middleware)
    return auth_client_factory(
        app,
        auth_config=auth_config,
        tenant_mounts=auth_config["tenant_mounts"],
    )


def _login(client, email: str, password: str = "testpass123", *, headers=None):
    response = client.post(
        "/auth/login",
        data={"username": email, "password": password},
        headers=headers,
    )
    return response


def _assert_no_auth_cookies(response, cookie_name="access_token"):
    set_cookie_headers = response.headers.get_list("set-cookie")
    assert not any(
        header.startswith((f"{cookie_name}=", "csrf_token="))
        for header in set_cookie_headers
    )


@pytest.mark.parametrize("origin_header", ["Origin", "Referer"], ids=["origin", "referer"])
def test_untrusted_origin_cannot_establish_password_cookie_before_authentication(
    auth_client_factory, monkeypatch, origin_header
):
    client = _client(auth_client_factory)
    create_test_user_with_role(client, email="login-origin@example.com")
    client.cookies.clear()

    from fast_domain.auth.api.routes import login as login_routes

    reserve_login_attempt = AsyncMock()
    monkeypatch.setattr(login_routes, "reserve_login_attempt", reserve_login_attempt)
    response = _login(
        client,
        "login-origin@example.com",
        "wrong-password",
        headers={origin_header: "https://evil.example"},
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "CSRF origin validation failed"}
    _assert_no_auth_cookies(response)
    reserve_login_attempt.assert_not_awaited()


@pytest.mark.parametrize(
    ("trusted_origins", "origin"),
    [
        (["https://app.example.test"], "https://app.example.test"),
        ([], "http://testserver"),
    ],
    ids=["trusted-origin", "same-origin"],
)
def test_password_login_allows_trusted_and_same_origins(
    auth_client_factory, trusted_origins, origin
):
    client = _client(auth_client_factory, csrf_trusted_origins=trusted_origins)
    email = "allowed-login-origin@example.com"
    create_test_user_with_role(client, email=email)
    client.cookies.clear()
    response = client.post(
        "/auth/login",
        data={"username": email, "password": "testpass123"},
        headers={"Origin": origin},
    )

    assert response.status_code == 200
    assert client.cookies.get("access_token") is not None


def test_password_login_without_browser_origin_signals_remains_available(
    auth_client_factory,
):
    client = _client(auth_client_factory)
    create_test_user_with_role(client, email="login-no-origin@example.com")
    client.cookies.clear()

    response = _login(client, "login-no-origin@example.com")

    assert response.status_code == 200
    assert client.cookies.get("access_token") is not None


def test_password_login_honors_trusted_forwarded_origin(
    auth_client_factory,
):
    client = _client(
        auth_client_factory,
        csrf_trusted_origins=[],
        csrf_trust_forwarded_origin=True,
    )
    email = "login-forwarded-origin@example.com"
    create_test_user_with_role(client, email=email)
    client.cookies.clear()

    response = client.post(
        "/auth/login",
        data={"username": email, "password": "testpass123"},
        headers={
            "Origin": "https://api.example.test",
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "api.example.test",
        },
    )

    assert response.status_code == 200


def test_password_login_rejects_cross_site_fetch_without_origin(
    auth_client_factory,
):
    client = _client(auth_client_factory)
    create_test_user_with_role(client, email="login-fetch-site@example.com")
    client.cookies.clear()

    response = client.post(
        "/auth/login",
        data={"username": "login-fetch-site@example.com", "password": "testpass123"},
        headers={"Sec-Fetch-Site": "cross-site"},
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "CSRF origin validation failed"}
    _assert_no_auth_cookies(response)


def test_password_login_with_existing_cookie_keeps_csrf_requirement(
    auth_client_factory,
):
    client = _client(auth_client_factory)
    auth_data = create_test_user_with_role(client, email="login-existing-cookie@example.com")

    missing_csrf = _login(
        client,
        "login-existing-cookie@example.com",
        headers={"Origin": "https://app.example.test"},
    )
    assert missing_csrf.status_code == 403
    assert missing_csrf.json() == {"detail": "CSRF token validation failed"}

    accepted = client.post(
        "/auth/login",
        data={"username": "login-existing-cookie@example.com", "password": "testpass123"},
        headers={
            "Origin": "https://app.example.test",
            CSRF_HEADER_NAME: auth_data["csrf_token"],
        },
    )

    assert accepted.status_code == 200


def test_tenant_password_login_rejects_untrusted_origin(
    auth_client_factory,
):
    client = _client(auth_client_factory)
    create_test_user_with_role(
        client,
        email="tenant-login-origin@example.com",
        tenant="a",
    )
    client.cookies.clear()

    response = client.post(
        "/a/auth/login",
        data={"username": "tenant-login-origin@example.com", "password": "testpass123"},
        headers={"Origin": "https://evil.example"},
    )

    assert response.status_code == 403
    _assert_no_auth_cookies(response, "a_access_token")


@pytest.mark.parametrize(
    ("path", "email"),
    [
        ("/auth/google/id-token", "google-origin@example.com"),
        ("/a/auth/google/id-token", "tenant-google-origin@example.com"),
    ],
    ids=["default-mount", "tenant-mount"],
)
async def test_google_id_token_login_checks_origin_before_identity_verification(
    auth_client_factory,
    google_id_token_verifier,
    path,
    email,
):
    client = _client(auth_client_factory)
    client.cookies.clear()
    google_id_token_verifier.return_value = google_identity(email=email)

    rejected = client.post(
        path,
        json={"id_token": "synthetic-google-credential"},
        headers={"Origin": "https://evil.example"},
    )

    assert rejected.status_code == 403
    _assert_no_auth_cookies(
        rejected,
        "a_access_token" if path.startswith("/a/") else "access_token",
    )
    google_id_token_verifier.assert_not_awaited()

    accepted = client.post(
        path,
        json={"id_token": "synthetic-google-credential"},
        headers={"Origin": "https://app.example.test"},
    )

    assert accepted.status_code == 200
    assert client.cookies.get("a_access_token" if path.startswith("/a/") else "access_token")
    google_id_token_verifier.assert_awaited_once()


@pytest.mark.parametrize(
    ("path", "email"),
    [
        ("/auth/google/id-token/code", "google-code-origin@example.com"),
        ("/a/auth/google/id-token/code", "tenant-google-code-origin@example.com"),
    ],
    ids=["default-mount", "tenant-mount"],
)
async def test_google_code_login_checks_origin_before_token_exchange(
    auth_client_factory,
    google_id_token_verifier,
    monkeypatch,
    path,
    email,
):
    client = _client(auth_client_factory)
    client.cookies.clear()
    google_id_token_verifier.return_value = google_identity(email=email)
    token_requests = mock_google_token_endpoint(
        monkeypatch,
        lambda _url, _data: httpx.Response(200, json={"id_token": "synthetic-id-token"}),
    )
    payload = {
        "code": "synthetic-google-code",
        "redirect_uri": "https://app.example.test/callback",
    }

    rejected = client.post(
        path,
        json=payload,
        headers={"Origin": "https://evil.example"},
    )

    assert rejected.status_code == 403
    _assert_no_auth_cookies(
        rejected,
        "a_access_token" if path.startswith("/a/") else "access_token",
    )
    assert token_requests == []
    google_id_token_verifier.assert_not_awaited()

    accepted = client.post(
        path,
        json=payload,
        headers={"Origin": "https://app.example.test"},
    )

    assert accepted.status_code == 200
    assert client.cookies.get("a_access_token" if path.startswith("/a/") else "access_token")
    assert len(token_requests) == 1
    google_id_token_verifier.assert_awaited_once()


def test_custom_auth_route_factories_reject_untrusted_origin(
    auth_client_factory,
    monkeypatch,
    google_id_token_verifier,
):
    from fast_domain import configure_middleware
    from fast_domain.auth.api.routes import (
        create_google_router,
        create_login_router,
    )
    from fast_domain.auth.api.routes import (
        google as google_routes,
    )
    from fast_domain.auth.api.routes import (
        login as login_routes,
    )
    from fast_domain.auth.backend import get_auth_mount

    auth_config = _auth_config()
    app = build_auth_app(auth_config=auth_config, middleware=configure_middleware)
    mount = get_auth_mount()
    app.include_router(create_login_router(mount), prefix="/custom/password")
    app.include_router(
        create_google_router(
            mount,
            path="/custom/google",
            allow_signup=True,
            signup_role="user",
            client_id="google-client-id",
            client_secret="google-client-secret",
            allowed_redirect_uris=["https://app.example.test/callback"],
        )
    )
    client = auth_client_factory(
        app,
        auth_config=auth_config,
        tenant_mounts=auth_config["tenant_mounts"],
    )
    create_test_user_with_role(client, email="custom-login-origin@example.com")
    client.cookies.clear()

    reserve_login_attempt = AsyncMock()
    monkeypatch.setattr(login_routes, "reserve_login_attempt", reserve_login_attempt)
    login_response = client.post(
        "/custom/password/login",
        data={"username": "custom-login-origin@example.com", "password": "wrong"},
        headers={"Origin": "https://evil.example"},
    )

    assert login_response.status_code == 403
    assert login_response.json() == {"detail": "CSRF origin validation failed"}
    assert login_response.headers.get_list("set-cookie") == []
    reserve_login_attempt.assert_not_awaited()

    google_reserve_login_attempt = AsyncMock()
    monkeypatch.setattr(google_routes, "reserve_login_attempt", google_reserve_login_attempt)
    google_id_token_verifier.return_value = google_identity(
        email="custom-google-origin@example.com"
    )
    token_requests = mock_google_token_endpoint(
        monkeypatch,
        lambda _url, _data: httpx.Response(
            200,
            json={"id_token": "synthetic-google-id-token"},
        ),
    )
    google_id_response = client.post(
        "/custom/google",
        json={"id_token": "synthetic-google-credential"},
        headers={"Origin": "https://evil.example"},
    )

    assert google_id_response.status_code == 403
    assert google_id_response.json() == {"detail": "CSRF origin validation failed"}
    assert google_id_response.headers.get_list("set-cookie") == []
    google_id_token_verifier.assert_not_awaited()

    google_code_response = client.post(
        "/custom/google/code",
        json={
            "code": "synthetic-google-code",
            "redirect_uri": "https://app.example.test/callback",
        },
        headers={"Origin": "https://evil.example"},
    )

    assert google_code_response.status_code == 403
    assert google_code_response.json() == {"detail": "CSRF origin validation failed"}
    assert google_code_response.headers.get_list("set-cookie") == []
    assert token_requests == []
    google_id_token_verifier.assert_not_awaited()
    google_reserve_login_attempt.assert_not_awaited()


def test_bearer_only_login_is_unchanged_by_cookie_origin_validation(
    auth_client_factory,
):
    client = _client(auth_client_factory, enable_cookie=False)
    create_test_user_with_role(client, email="bearer-only-login@example.com")
    client.cookies.clear()

    response = client.post(
        "/auth/login",
        data={"username": "bearer-only-login@example.com", "password": "testpass123"},
        headers={"Origin": "https://evil.example"},
    )

    assert response.status_code == 200
    assert "access_token" in response.json()
    _assert_no_auth_cookies(response)
