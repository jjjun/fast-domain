"""Concurrent password and Google sign-in attempts against the failure limits."""

import asyncio
from dataclasses import replace

import httpx

from fast_domain.auth.api.routes import google as google_routes
from fast_domain.auth.google import (
    GOOGLE_ID_TOKEN_INVALID,
    GOOGLE_JWKS_UNAVAILABLE,
    GoogleIdentityError,
)
from fast_domain.auth.manager import UserManager
from fast_domain.testing import create_test_user_with_role
from tests.integration_tests._google_helpers import configured_google_client
from tests.support.auth import build_auth_app
from tests.support.concurrency import InFlightGate

LIMIT = 3
TOTAL = 8


def _password_login_client(auth_client_factory, test_config, **limits):
    auth_config = {
        "allow_user_registration": True,
        "login_rate_limit_enabled": True,
        "rate_limit_store": "memory",
        "login_rate_limit_window_seconds": 60,
        "login_rate_limit_max_failed_by_email": 0,
        "login_rate_limit_max_failed_by_ip": 0,
        "login_rate_limit_max_failed_by_email_ip": 0,
        **limits,
    }
    test_config.auth = replace(test_config.auth, **{"enable": True, **auth_config})
    app = build_auth_app(auth_config=auth_config)
    return auth_client_factory(app, auth_config=auth_config)


async def _post_concurrently(app, gate, path, **request):
    """POST ``TOTAL`` times at once; 429s settle in the gate, the rest are held."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as http:

        async def attempt():
            response = await http.post(path, **request)
            if response.status_code == 429:
                gate.settle()
            return response

        return await asyncio.gather(*(attempt() for _ in range(TOTAL)))


def _assert_stopped_at_limit(gate, responses, *, rejected_status):
    status_codes = sorted(response.status_code for response in responses)
    assert gate.verifier_calls == LIMIT
    assert status_codes == [rejected_status] * LIMIT + [429] * (TOTAL - LIMIT)
    for response in responses:
        if response.status_code == 429:
            assert int(response.headers["Retry-After"]) >= 1
            assert response.json()["retry_after"] == int(response.headers["Retry-After"])


async def test_concurrent_wrong_password_logins_stop_at_the_limit(
    auth_client_factory, test_config, monkeypatch
):
    client = _password_login_client(
        auth_client_factory,
        test_config,
        login_rate_limit_max_failed_by_email_ip=LIMIT,
    )
    gate = InFlightGate(TOTAL)

    async def authenticate(self, credentials):
        await gate.verify()
        return None

    monkeypatch.setattr(UserManager, "authenticate", authenticate)

    responses = await _post_concurrently(
        client.app,
        gate,
        "/auth/login",
        data={"username": "user@example.com", "password": "wrong-password"},
    )

    _assert_stopped_at_limit(gate, responses, rejected_status=400)


async def test_concurrent_google_id_token_failures_stop_at_the_limit(
    auth_client_factory, test_config, monkeypatch
):
    client = configured_google_client(
        auth_client_factory,
        test_config,
        auth_overrides={"login_rate_limit_max_failed_by_ip": LIMIT},
    )
    gate = InFlightGate(TOTAL)

    async def verify_google_id_token(*_args, **_kwargs):
        await gate.verify()
        raise GoogleIdentityError(GOOGLE_ID_TOKEN_INVALID)

    monkeypatch.setattr(google_routes, "verify_google_id_token", verify_google_id_token)

    responses = await _post_concurrently(
        client.app,
        gate,
        "/auth/google/id-token",
        json={"id_token": "credential"},
    )

    _assert_stopped_at_limit(gate, responses, rejected_status=400)


async def test_concurrent_google_code_failures_stop_at_the_limit(
    auth_client_factory, test_config, monkeypatch
):
    client = configured_google_client(
        auth_client_factory,
        test_config,
        auth_overrides={
            "google_client_secret": "google-client-secret",
            "google_allowed_redirect_uris": ["https://app.example.com/callback"],
            "login_rate_limit_max_failed_by_ip": LIMIT,
        },
    )
    gate = InFlightGate(TOTAL)

    async def exchange_authorization_code(_url, _data):
        await gate.verify()
        error = {"error": "invalid_grant"}
        return httpx.Response(400, json=error), error

    monkeypatch.setattr(
        google_routes, "exchange_authorization_code", exchange_authorization_code
    )

    responses = await _post_concurrently(
        client.app,
        gate,
        "/auth/google/id-token/code",
        json={"code": "code", "redirect_uri": "https://app.example.com/callback"},
    )

    _assert_stopped_at_limit(gate, responses, rejected_status=400)


def test_successful_logins_do_not_consume_failure_attempts(
    auth_client_factory, test_config
):
    client = _password_login_client(
        auth_client_factory,
        test_config,
        login_rate_limit_max_failed_by_email=2,
        login_rate_limit_max_failed_by_ip=2,
        login_rate_limit_max_failed_by_email_ip=2,
    )
    create_test_user_with_role(
        client, email="reserve-success@example.com", password="password123", role="user"
    )
    credentials = {"username": "reserve-success@example.com", "password": "password123"}

    for _ in range(5):
        assert client.post("/auth/login", data=credentials).status_code == 200

    wrong_password = {**credentials, "password": "wrong-password"}
    assert client.post("/auth/login", data=wrong_password).status_code == 400
    assert client.post("/auth/login", data=wrong_password).status_code == 400
    assert client.post("/auth/login", data=wrong_password).status_code == 429


def test_google_provider_outage_does_not_consume_attempts(
    auth_client_factory, test_config, google_id_token_verifier
):
    google_id_token_verifier.side_effect = GoogleIdentityError(GOOGLE_JWKS_UNAVAILABLE)
    client = configured_google_client(
        auth_client_factory,
        test_config,
        auth_overrides={"login_rate_limit_max_failed_by_ip": 1},
    )

    statuses = [
        client.post("/auth/google/id-token", json={"id_token": "credential"}).status_code
        for _ in range(3)
    ]

    assert statuses == [503, 503, 503]
