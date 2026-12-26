"""The response of a successful sign-in on each entry point.

Password login, Google ID token sign-in and Google authorization-code sign-in
return the same ``TokenResponse`` body and set the same auth and CSRF cookies.
Password login additionally sets the login-device cookie, first.
"""

from __future__ import annotations

import logging
from datetime import datetime

import httpx
import jwt
import pytest

from fast_domain.auth.config import GoogleSignupProfile
from fast_domain.auth.csrf import CSRF_HEADER_NAME, validate_csrf_token
from fast_domain.testing import create_test_user_with_role, mock_google_token_endpoint
from tests.integration_tests._google_helpers import google_identity
from tests.support.auth import build_auth_app, two_tenant_mounts

SECRET = "sign-in-session-test-secret-with-32-bytes"
REDIRECT_URI = "https://app.example.test/callback"
ACCESS_TOKEN_MINUTES = 45
CSRF_TTL_SECONDS = 600
DEVICE_COOKIE_SECONDS = 86400

MOUNTS = {
    "default-mount": {
        "tenant": None,
        "login": "/auth/login",
        "google": "/auth/google/id-token",
        "auth_cookie": "access_token",
        "csrf_cookie": "csrf_token",
        "device_cookie": "login_device_cookie",
        "audience": "fastapi-users:auth",
    },
    "tenant-mount": {
        "tenant": "a",
        "login": "/a/auth/login",
        "google": "/a/auth/google/id-token",
        "auth_cookie": "a_access_token",
        "csrf_cookie": "a_csrf_token",
        "device_cookie": "a_login_device_cookie",
        "audience": "fast-domain:a",
    },
}

# Header names of a sign-in response that sets the auth cookie and the CSRF
# cookie, in the order they are sent.
SESSION_HEADER_NAMES = [
    "content-length",
    "content-type",
    "set-cookie",
    "x-csrf-token",
    "set-cookie",
]

COOKIE_SETTINGS = {
    "lax-insecure": {
        "cookie_secure": False,
        "cookie_httponly": True,
        "cookie_samesite": "lax",
    },
    "strict-secure": {
        "cookie_secure": True,
        "cookie_httponly": False,
        "cookie_samesite": "strict",
    },
}


def _client(auth_client_factory, **auth_overrides):
    auth_config = {
        "secret_key": SECRET,
        "allow_user_registration": True,
        "tenant_mounts": two_tenant_mounts(),
        "access_token_expire_minutes": ACCESS_TOKEN_MINUTES,
        "csrf_token_ttl_seconds": CSRF_TTL_SECONDS,
        "login_device_cookie_max_age_seconds": DEVICE_COOKIE_SECONDS,
        **COOKIE_SETTINGS["lax-insecure"],
        "google_client_id": "google-client-id",
        "google_client_secret": "google-client-secret",
        "google_allowed_redirect_uris": [REDIRECT_URI],
        "google_signup_profiles": [
            GoogleSignupProfile(path="/auth/google/id-token", allow_signup=True),
            GoogleSignupProfile(
                path="/a/auth/google/id-token",
                allow_signup=True,
                tenant="a",
            ),
        ],
        **auth_overrides,
    }
    app = build_auth_app(auth_config=auth_config)
    return auth_client_factory(
        app,
        auth_config=auth_config,
        tenant_mounts=auth_config["tenant_mounts"],
    )


def _header_names(response) -> list[str]:
    """Return the response header names in the order they were sent."""
    return [name.decode("latin-1").lower() for name, _ in response.headers.raw]


def _set_cookies(response) -> list[tuple[str, str, dict[str, str | bool]]]:
    """Return every ``Set-Cookie`` header as (name, value, attributes), in order."""
    cookies = []
    for header in response.headers.get_list("set-cookie"):
        name_value, *raw_attributes = header.split("; ")
        name, _, value = name_value.partition("=")
        attributes: dict[str, str | bool] = {}
        for raw_attribute in raw_attributes:
            key, separator, attribute_value = raw_attribute.partition("=")
            attributes[key.lower()] = attribute_value if separator else True
        cookies.append((name, value, attributes))
    return cookies


def _session_cookie_attributes(settings: dict) -> tuple[dict, dict]:
    """Return the expected attributes of the auth cookie and of the CSRF cookie."""
    shared: dict[str, str | bool] = {"path": "/", "samesite": settings["cookie_samesite"]}
    if settings["cookie_secure"]:
        shared["secure"] = True
    auth_cookie = {**shared, "max-age": str(ACCESS_TOKEN_MINUTES * 60)}
    if settings["cookie_httponly"]:
        auth_cookie["httponly"] = True
    csrf_cookie = {**shared, "max-age": str(CSRF_TTL_SECONDS)}
    return auth_cookie, csrf_cookie


def _device_cookie_attributes(settings: dict, login_path: str) -> dict:
    attributes: dict[str, str | bool] = {
        "httponly": True,
        "max-age": str(DEVICE_COOKIE_SECONDS),
        "path": login_path,
        "samesite": settings["cookie_samesite"],
    }
    if settings["cookie_secure"]:
        attributes["secure"] = True
    return attributes


def _assert_token_body(response, *, audience: str, with_csrf: bool) -> dict:
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    data = response.json()
    assert set(data) == {
        "access_token",
        "token_type",
        "expires_in",
        "expires_at",
        "csrf_token",
    }
    assert data["token_type"] == "bearer"
    claims = jwt.decode(
        data["access_token"],
        SECRET,
        algorithms=["HS256"],
        audience=audience,
    )
    expires_at = datetime.fromisoformat(data["expires_at"].replace("Z", "+00:00"))
    assert int(expires_at.timestamp()) == claims["exp"]
    assert claims["exp"] - claims["iat"] == ACCESS_TOKEN_MINUTES * 60
    assert ACCESS_TOKEN_MINUTES * 60 - 5 <= data["expires_in"] <= ACCESS_TOKEN_MINUTES * 60
    if with_csrf:
        assert data["csrf_token"] == response.headers[CSRF_HEADER_NAME]
        # The CSRF token is bound to the access token issued by the same response.
        assert validate_csrf_token(
            data["csrf_token"], data["access_token"], data["csrf_token"]
        )
        assert not validate_csrf_token(
            data["csrf_token"], "another-access-token", data["csrf_token"]
        )
    else:
        assert data["csrf_token"] is None
        assert CSRF_HEADER_NAME not in response.headers
    return data


def _assert_session_cookies(cookies, data, mount, settings) -> None:
    """``cookies`` are exactly the auth cookie followed by the CSRF cookie."""
    auth_attributes, csrf_attributes = _session_cookie_attributes(settings)
    assert cookies == [
        (mount["auth_cookie"], data["access_token"], auth_attributes),
        (mount["csrf_cookie"], data["csrf_token"], csrf_attributes),
    ]


def _password_login(client, mount, email: str):
    create_test_user_with_role(client, email=email, tenant=mount["tenant"])
    client.cookies.clear()
    return client.post(
        mount["login"],
        data={"username": email, "password": "testpass123"},
    )


def _mock_code_exchange(monkeypatch):
    return mock_google_token_endpoint(
        monkeypatch,
        lambda _url, _data: httpx.Response(200, json={"id_token": "exchanged-id-token"}),
    )


def _google_sign_in(client, mount, flow: str):
    if flow == "id-token":
        return client.post(mount["google"], json={"id_token": "google-credential"})
    return client.post(
        f"{mount['google']}/code",
        json={"code": "authorization-code", "redirect_uri": REDIRECT_URI},
    )


@pytest.mark.parametrize("mount_id", list(MOUNTS))
@pytest.mark.parametrize("settings_id", list(COOKIE_SETTINGS))
def test_password_login_sets_device_auth_and_csrf_cookies_in_that_order(
    auth_client_factory, mount_id, settings_id
):
    mount = MOUNTS[mount_id]
    settings = COOKIE_SETTINGS[settings_id]
    client = _client(auth_client_factory, **settings)

    response = _password_login(client, mount, "session-cookies@example.com")

    data = _assert_token_body(response, audience=mount["audience"], with_csrf=True)
    cookies = _set_cookies(response)
    assert [name for name, _, _ in cookies] == [
        mount["device_cookie"],
        mount["auth_cookie"],
        mount["csrf_cookie"],
    ]
    assert cookies[0][2] == _device_cookie_attributes(settings, mount["login"])
    _assert_session_cookies(cookies[1:], data, mount, settings)
    assert _header_names(response) == [
        "content-length",
        "content-type",
        "set-cookie",
        "set-cookie",
        "x-csrf-token",
        "set-cookie",
    ]


@pytest.mark.parametrize("mount_id", list(MOUNTS))
def test_password_login_without_cookie_auth_sets_only_the_device_cookie(
    auth_client_factory, mount_id
):
    mount = MOUNTS[mount_id]
    client = _client(auth_client_factory, enable_cookie=False)

    response = _password_login(client, mount, "bearer-only-session@example.com")

    _assert_token_body(response, audience=mount["audience"], with_csrf=False)
    cookies = _set_cookies(response)
    assert [name for name, _, _ in cookies] == [mount["device_cookie"]]
    assert cookies[0][2] == _device_cookie_attributes(
        COOKIE_SETTINGS["lax-insecure"], mount["login"]
    )
    assert _header_names(response) == [
        "content-length",
        "content-type",
        "set-cookie",
    ]


def test_password_login_without_device_cookie_sets_only_auth_and_csrf_cookies(
    auth_client_factory,
):
    mount = MOUNTS["default-mount"]
    client = _client(auth_client_factory, login_device_cookie_enabled=False)

    response = _password_login(client, mount, "no-device-cookie@example.com")

    data = _assert_token_body(response, audience=mount["audience"], with_csrf=True)
    _assert_session_cookies(
        _set_cookies(response), data, mount, COOKIE_SETTINGS["lax-insecure"]
    )
    assert _header_names(response) == SESSION_HEADER_NAMES


@pytest.mark.parametrize("flow", ["id-token", "code"])
@pytest.mark.parametrize("mount_id", list(MOUNTS))
@pytest.mark.parametrize("settings_id", list(COOKIE_SETTINGS))
def test_google_sign_in_sets_auth_and_csrf_cookies_in_that_order(
    auth_client_factory,
    monkeypatch,
    google_id_token_verifier,
    flow,
    mount_id,
    settings_id,
):
    mount = MOUNTS[mount_id]
    settings = COOKIE_SETTINGS[settings_id]
    client = _client(auth_client_factory, **settings)
    google_id_token_verifier.return_value = google_identity(
        email="google-session-cookies@example.com"
    )
    _mock_code_exchange(monkeypatch)

    response = _google_sign_in(client, mount, flow)

    data = _assert_token_body(response, audience=mount["audience"], with_csrf=True)
    # No login-device cookie: Google sign-in is limited by client IP only.
    _assert_session_cookies(_set_cookies(response), data, mount, settings)
    assert _header_names(response) == SESSION_HEADER_NAMES


@pytest.mark.parametrize("flow", ["id-token", "code"])
@pytest.mark.parametrize("mount_id", list(MOUNTS))
def test_google_sign_in_without_cookie_auth_sets_no_cookie(
    auth_client_factory,
    monkeypatch,
    google_id_token_verifier,
    flow,
    mount_id,
):
    mount = MOUNTS[mount_id]
    client = _client(auth_client_factory, enable_cookie=False)
    google_id_token_verifier.return_value = google_identity(
        email="google-bearer-only@example.com"
    )
    _mock_code_exchange(monkeypatch)

    response = _google_sign_in(client, mount, flow)

    _assert_token_body(response, audience=mount["audience"], with_csrf=False)
    assert _set_cookies(response) == []
    assert _header_names(response) == ["content-length", "content-type"]


@pytest.mark.parametrize("flow", ["id-token", "code"])
def test_google_sign_in_token_authenticates_the_signed_in_user(
    auth_client_factory, monkeypatch, google_id_token_verifier, flow
):
    mount = MOUNTS["tenant-mount"]
    client = _client(auth_client_factory)
    google_id_token_verifier.return_value = google_identity(
        email="google-me@example.com"
    )
    _mock_code_exchange(monkeypatch)

    response = _google_sign_in(client, mount, flow)

    data = _assert_token_body(response, audience=mount["audience"], with_csrf=True)
    client.cookies.clear()
    me = client.get(
        "/a/auth/me",
        headers={"Authorization": f"Bearer {data['access_token']}"},
    )
    assert me.status_code == 200
    assert me.json()["email"] == "google-me@example.com"
    assert me.json()["tenant"] == "a"
    claims = jwt.decode(
        data["access_token"], SECRET, algorithms=["HS256"], audience=mount["audience"]
    )
    assert claims["sub"] == str(me.json()["id"])
    # The default mount does not accept the tenant mount's token.
    assert (
        client.get(
            "/auth/me",
            headers={"Authorization": f"Bearer {data['access_token']}"},
        ).status_code
        == 401
    )


@pytest.mark.parametrize("flow", ["id-token", "code"])
def test_google_sign_in_logs_success_at_debug_with_the_subject_only(
    auth_client_factory, monkeypatch, google_id_token_verifier, caplog, flow
):
    mount = MOUNTS["default-mount"]
    client = _client(auth_client_factory)
    google_id_token_verifier.return_value = google_identity(
        subject="logged-google-subject",
        email="google-debug-log@example.com",
    )
    _mock_code_exchange(monkeypatch)
    caplog.set_level(logging.DEBUG, logger="fast_domain.auth.google_signin")

    response = _google_sign_in(client, mount, flow)

    assert response.status_code == 200
    records = [
        record
        for record in caplog.records
        if record.name == "fast_domain.auth.google_signin"
    ]
    assert [(record.levelname, record.getMessage()) for record in records] == [
        ("INFO", "Google account provisioned"),
        ("DEBUG", "Google ID token sign-in succeeded"),
    ]
    assert records[1].sub == "logged-google-subject"
    assert response.json()["access_token"] not in caplog.text
    assert "google-debug-log@example.com" not in caplog.text
