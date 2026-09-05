"""Integration tests for the Google authorization-code exchange endpoint."""

import logging
from unittest.mock import AsyncMock

import httpx
import pytest

from fast_domain.auth.api.routes import google as google_routes
from fast_domain.auth.api.routes.google import GOOGLE_REDIRECT_URI_NOT_ALLOWED
from fast_domain.testing import mock_google_token_endpoint
from tests.integration_tests._google_helpers import (
    _configured_google_client,
    _google_identity,
    reset_rate_limit_store,  # noqa: F401
)


def test_google_code_route_is_mounted_only_with_client_secret(
    auth_client_factory,
    test_config,
):
    without_secret = _configured_google_client(auth_client_factory, test_config)

    assert without_secret.post("/auth/google/id-token/code", json={}).status_code == 404

    with_secret = _configured_google_client(
        auth_client_factory,
        test_config,
        auth_overrides={
            "google_client_secret": "google-client-secret",
            "google_allowed_redirect_uris": ["https://app.example.com/callback"],
        },
    )

    response = with_secret.post("/auth/google/id-token/code", json={})

    assert response.status_code == 422


def test_google_code_rejects_unlisted_redirect_before_exchange(
    auth_client_factory,
    test_config,
    monkeypatch,
):
    client = _configured_google_client(
        auth_client_factory,
        test_config,
        auth_overrides={
            "google_client_secret": "google-client-secret",
            "google_allowed_redirect_uris": ["https://app.example.com/callback"],
        },
    )
    requests = mock_google_token_endpoint(
        monkeypatch,
        lambda _url, _data: httpx.Response(200, json={"id_token": "unused"}),
    )

    response = client.post(
        "/auth/google/id-token/code",
        json={"code": "code", "redirect_uri": "https://attacker.example.com/callback"},
    )

    assert response.status_code == 400
    assert response.json() == {"detail": GOOGLE_REDIRECT_URI_NOT_ALLOWED}
    assert requests == []


@pytest.mark.asyncio
async def test_google_code_exchange_matches_id_token_response_and_drops_tokens(
    auth_client_factory,
    test_config,
    test_user,
    monkeypatch,
    caplog,
):
    client_secret = "configured-google-client-secret"
    caplog.set_level(logging.DEBUG, logger=google_routes.__name__)

    async def verify(*_args, **_kwargs):
        return _google_identity(email=test_user.email)

    requests = mock_google_token_endpoint(
        monkeypatch,
        lambda _url, _data: httpx.Response(
            200,
            json={
                "id_token": "google-id-token",
                "access_token": "provider-access-token",
                "refresh_token": "provider-refresh-token",
            },
        ),
    )
    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
    client = _configured_google_client(
        auth_client_factory,
        test_config,
        auth_overrides={
            "google_client_secret": client_secret,
            "google_allowed_redirect_uris": ["https://app.example.com/callback"],
        },
    )

    response = client.post(
        "/auth/google/id-token/code",
        json={"code": "authorization-code", "redirect_uri": "https://app.example.com/callback"},
    )

    assert response.status_code == 200
    assert set(response.json()) == {
        "access_token",
        "token_type",
        "expires_in",
        "expires_at",
        "csrf_token",
    }
    assert "provider-access-token" not in response.text
    assert "provider-refresh-token" not in response.text
    assert client_secret not in caplog.text
    assert "provider-access-token" not in caplog.text
    assert "provider-refresh-token" not in caplog.text
    assert requests == [
        (
            "https://oauth2.googleapis.com/token",
            {
                "grant_type": "authorization_code",
                "code": "authorization-code",
                "redirect_uri": "https://app.example.com/callback",
                "client_id": "google-client-id",
                "client_secret": client_secret,
            },
        )
    ]


def test_google_code_invalid_grant_records_login_failure(
    auth_client_factory,
    test_config,
    monkeypatch,
):
    record_failure = AsyncMock()
    mock_google_token_endpoint(
        monkeypatch,
        lambda _url, _data: httpx.Response(400, json={"error": "invalid_grant"}),
    )
    monkeypatch.setattr(
        "fast_domain.auth.api.routes.google.record_login_failure",
        record_failure,
    )
    client = _configured_google_client(
        auth_client_factory,
        test_config,
        auth_overrides={
            "google_client_secret": "google-client-secret",
            "google_allowed_redirect_uris": ["https://app.example.com/callback"],
        },
    )

    response = client.post(
        "/auth/google/id-token/code",
        json={"code": "invalid-code", "redirect_uri": "https://app.example.com/callback"},
    )

    assert response.status_code == 400
    assert response.json() == {"detail": google_routes.GOOGLE_CODE_INVALID}
    record_failure.assert_awaited_once()


@pytest.mark.parametrize("failure", ["network", "server"])
def test_google_code_endpoint_unavailable_does_not_record_login_failure(
    auth_client_factory,
    test_config,
    monkeypatch,
    failure,
):
    record_failure = AsyncMock()

    def token_endpoint(_url, _data):
        if failure == "network":
            raise httpx.ConnectError(
                "unavailable",
                request=httpx.Request("POST", "https://oauth2.googleapis.com/token"),
            )
        return httpx.Response(500)

    mock_google_token_endpoint(monkeypatch, token_endpoint)
    monkeypatch.setattr(
        "fast_domain.auth.api.routes.google.record_login_failure",
        record_failure,
    )
    client = _configured_google_client(
        auth_client_factory,
        test_config,
        auth_overrides={
            "google_client_secret": "google-client-secret",
            "google_allowed_redirect_uris": ["https://app.example.com/callback"],
        },
    )

    response = client.post(
        "/auth/google/id-token/code",
        json={"code": "code", "redirect_uri": "https://app.example.com/callback"},
    )

    assert response.status_code == 503
    assert response.json() == {"detail": google_routes.GOOGLE_TOKEN_ENDPOINT_UNAVAILABLE}
    record_failure.assert_not_awaited()


@pytest.mark.parametrize("code_verifier", [None, "pkce-verifier"])
def test_google_code_forwards_code_verifier_only_when_provided(
    auth_client_factory,
    test_config,
    test_user,
    monkeypatch,
    code_verifier,
):
    async def verify(*_args, **_kwargs):
        return _google_identity(email=test_user.email)

    requests = mock_google_token_endpoint(
        monkeypatch,
        lambda _url, _data: httpx.Response(200, json={"id_token": "google-id-token"}),
    )
    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
    client = _configured_google_client(
        auth_client_factory,
        test_config,
        auth_overrides={
            "google_client_secret": "google-client-secret",
            "google_allowed_redirect_uris": ["https://app.example.com/callback"],
        },
    )
    payload = {"code": "code", "redirect_uri": "https://app.example.com/callback"}
    if code_verifier is not None:
        payload["code_verifier"] = code_verifier

    response = client.post("/auth/google/id-token/code", json=payload)

    assert response.status_code == 200
    assert ("code_verifier" in requests[0][1]) is (code_verifier is not None)
    if code_verifier is not None:
        assert requests[0][1]["code_verifier"] == code_verifier


def test_google_code_rate_limit_rejects_before_token_exchange(
    auth_client_factory,
    test_config,
    monkeypatch,
):
    requests = mock_google_token_endpoint(
        monkeypatch,
        lambda _url, _data: httpx.Response(400, json={"error": "invalid_grant"}),
    )
    client = _configured_google_client(
        auth_client_factory,
        test_config,
        auth_overrides={
            "google_client_secret": "google-client-secret",
            "google_allowed_redirect_uris": ["https://app.example.com/callback"],
            "login_rate_limit_max_failed_by_ip": 1,
        },
    )
    payload = {"code": "code", "redirect_uri": "https://app.example.com/callback"}

    first = client.post("/auth/google/id-token/code", json=payload)
    response = client.post("/auth/google/id-token/code", json=payload)

    assert first.status_code == 400
    assert response.status_code == 429
    assert len(requests) == 1
