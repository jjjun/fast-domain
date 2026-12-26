"""Verification, failure responses and attempt accounting of both Google routes.

``POST {profile.path}`` takes the ID token from the request; ``POST
{profile.path}/code`` takes it from the token endpoint. From there both routes
verify it the same way, answer the same errors, and share one client-IP
counter of failed attempts.
"""

from __future__ import annotations

import httpx
import pytest

from fast_domain.auth.api.routes.google import (
    GOOGLE_REDIRECT_URI_NOT_ALLOWED,
    GOOGLE_TOKEN_ENDPOINT_UNAVAILABLE,
)
from fast_domain.auth.google import (
    GOOGLE_DOMAIN_NOT_ALLOWED,
    GOOGLE_EMAIL_NOT_VERIFIED,
    GOOGLE_ID_TOKEN_INVALID,
    GOOGLE_JWKS_UNAVAILABLE,
    GoogleIdentityError,
)
from fast_domain.auth.google_signin import (
    GOOGLE_ACCOUNT_INACTIVE,
    GOOGLE_ACCOUNT_NOT_REGISTERED,
)
from fast_domain.testing import mock_google_token_endpoint
from tests.integration_tests._google_helpers import (
    configured_google_client,
    google_identity,
)

REDIRECT_URI = "https://app.example.com/callback"
ID_TOKEN_PATH = "/auth/google/id-token"
CODE_PATH = "/auth/google/id-token/code"
FLOWS = ["id-token", "code"]


def _client(auth_client_factory, test_config, *, profile_overrides=None, **auth_overrides):
    return configured_google_client(
        auth_client_factory,
        test_config,
        auth_overrides={
            "google_client_secret": "google-client-secret",
            "google_allowed_redirect_uris": [REDIRECT_URI],
            **auth_overrides,
        },
        profile_overrides=profile_overrides,
    )


def _mock_code_exchange(monkeypatch, handler=None):
    """Answer authorization-code exchanges with an ID token; return the requests."""
    return mock_google_token_endpoint(
        monkeypatch,
        handler
        or (lambda _url, _data: httpx.Response(200, json={"id_token": "exchanged-id-token"})),
    )


def _sign_in(client, flow: str, **extra):
    if flow == "id-token":
        return client.post(ID_TOKEN_PATH, json={"id_token": "request-id-token", **extra})
    return client.post(
        CODE_PATH,
        json={"code": "authorization-code", "redirect_uri": REDIRECT_URI, **extra},
    )


def _assert_error(response, status_code: int, detail: str) -> None:
    assert response.status_code == status_code
    assert response.json() == {"detail": detail}
    assert response.headers.get_list("set-cookie") == []
    assert set(response.headers.keys()) == {"content-length", "content-type"}


def _assert_rate_limited(response, *, detail: str, window_seconds: int) -> None:
    assert response.status_code == 429
    retry_after = response.json()["retry_after"]
    assert response.json() == {"detail": detail, "retry_after": retry_after}
    assert 1 <= retry_after <= window_seconds
    assert response.headers["Retry-After"] == str(retry_after)
    assert response.headers.get_list("set-cookie") == []
    assert set(response.headers.keys()) == {
        "content-length",
        "content-type",
        "retry-after",
    }


@pytest.mark.parametrize("flow", FLOWS)
@pytest.mark.parametrize(
    ("request_nonce", "profile_require_nonce"),
    [("request-nonce", True), (None, False)],
    ids=["nonce-required", "nonce-optional"],
)
async def test_google_route_verifies_the_id_token_with_request_nonce_and_profile_settings(
    auth_client_factory,
    test_config,
    test_user,
    monkeypatch,
    google_id_token_verifier,
    flow,
    request_nonce,
    profile_require_nonce,
):
    from fast_domain.config import config

    google_id_token_verifier.return_value = google_identity(email=test_user.email)
    _mock_code_exchange(monkeypatch)
    client = _client(
        auth_client_factory,
        test_config,
        profile_overrides={
            "client_id": "profile-client-id",
            "require_nonce": profile_require_nonce,
        },
    )
    extra = {} if request_nonce is None else {"nonce": request_nonce}

    response = _sign_in(client, flow, **extra)

    assert response.status_code == 200
    google_id_token_verifier.assert_awaited_once()
    call = google_id_token_verifier.await_args
    assert call.args == (
        "request-id-token" if flow == "id-token" else "exchanged-id-token",
    )
    assert set(call.kwargs) == {
        "auth_config",
        "expected_nonce",
        "client_id",
        "require_nonce",
    }
    assert call.kwargs["auth_config"] is config.auth
    assert call.kwargs["expected_nonce"] == request_nonce
    assert call.kwargs["client_id"] == "profile-client-id"
    assert call.kwargs["require_nonce"] is profile_require_nonce


@pytest.mark.parametrize("flow", FLOWS)
@pytest.mark.parametrize(
    ("reason", "expected_status"),
    [
        (GOOGLE_ID_TOKEN_INVALID, 400),
        ("UNLISTED_REASON", 400),
        (GOOGLE_EMAIL_NOT_VERIFIED, 403),
        (GOOGLE_DOMAIN_NOT_ALLOWED, 403),
        (GOOGLE_JWKS_UNAVAILABLE, 503),
    ],
)
def test_rejected_google_identity_returns_its_reason_on_both_routes(
    auth_client_factory,
    test_config,
    monkeypatch,
    google_id_token_verifier,
    flow,
    reason,
    expected_status,
):
    google_id_token_verifier.side_effect = GoogleIdentityError(reason)
    _mock_code_exchange(monkeypatch)
    client = _client(auth_client_factory, test_config)

    response = _sign_in(client, flow)

    _assert_error(response, expected_status, reason)


@pytest.mark.parametrize("flow", FLOWS)
@pytest.mark.parametrize(
    ("reason", "expected_status"),
    [
        (GOOGLE_ID_TOKEN_INVALID, 400),
        (GOOGLE_EMAIL_NOT_VERIFIED, 403),
        (GOOGLE_DOMAIN_NOT_ALLOWED, 403),
    ],
)
def test_rejected_google_identity_counts_as_a_failed_attempt_on_both_routes(
    auth_client_factory,
    test_config,
    monkeypatch,
    google_id_token_verifier,
    flow,
    reason,
    expected_status,
):
    google_id_token_verifier.side_effect = GoogleIdentityError(reason)
    token_requests = _mock_code_exchange(monkeypatch)
    client = _client(
        auth_client_factory,
        test_config,
        login_rate_limit_max_failed_by_ip=1,
        login_rate_limit_window_seconds=120,
        login_rate_limit_detail="Slow down.",
    )

    first = _sign_in(client, flow)
    second = _sign_in(client, flow)

    _assert_error(first, expected_status, reason)
    _assert_rate_limited(second, detail="Slow down.", window_seconds=120)
    # The blocked request is answered before any exchange or verification.
    google_id_token_verifier.assert_awaited_once()
    assert len(token_requests) == (1 if flow == "code" else 0)


@pytest.mark.parametrize("flow", FLOWS)
def test_google_jwks_outage_does_not_count_as_a_failed_attempt_on_both_routes(
    auth_client_factory,
    test_config,
    monkeypatch,
    google_id_token_verifier,
    flow,
):
    google_id_token_verifier.side_effect = GoogleIdentityError(GOOGLE_JWKS_UNAVAILABLE)
    _mock_code_exchange(monkeypatch)
    client = _client(
        auth_client_factory,
        test_config,
        login_rate_limit_max_failed_by_ip=1,
    )

    outages = [_sign_in(client, flow) for _ in range(3)]

    for response in outages:
        _assert_error(response, 503, GOOGLE_JWKS_UNAVAILABLE)

    # The counter is still empty: one rejected credential is admitted, the next is not.
    google_id_token_verifier.side_effect = GoogleIdentityError(GOOGLE_ID_TOKEN_INVALID)
    assert _sign_in(client, flow).status_code == 400
    assert _sign_in(client, flow).status_code == 429


@pytest.mark.parametrize("failure", ["network", "server"])
def test_google_token_endpoint_outage_does_not_count_as_a_failed_attempt(
    auth_client_factory,
    test_config,
    monkeypatch,
    google_id_token_verifier,
    failure,
):
    def token_endpoint(_url, _data):
        if failure == "network":
            raise httpx.ConnectError(
                "unavailable",
                request=httpx.Request("POST", "https://oauth2.googleapis.com/token"),
            )
        return httpx.Response(502)

    _mock_code_exchange(monkeypatch, token_endpoint)
    client = _client(
        auth_client_factory,
        test_config,
        login_rate_limit_max_failed_by_ip=1,
    )

    outages = [_sign_in(client, "code") for _ in range(3)]

    for response in outages:
        _assert_error(response, 503, GOOGLE_TOKEN_ENDPOINT_UNAVAILABLE)
    google_id_token_verifier.assert_not_awaited()


def test_unlisted_redirect_uri_counts_as_a_failed_attempt(
    auth_client_factory,
    test_config,
    monkeypatch,
    google_id_token_verifier,
):
    token_requests = _mock_code_exchange(monkeypatch)
    client = _client(
        auth_client_factory,
        test_config,
        login_rate_limit_max_failed_by_ip=1,
    )
    payload = {"code": "code", "redirect_uri": "https://attacker.example.com/callback"}

    first = client.post(CODE_PATH, json=payload)
    second = client.post(CODE_PATH, json=payload)

    _assert_error(first, 400, GOOGLE_REDIRECT_URI_NOT_ALLOWED)
    assert second.status_code == 429
    assert token_requests == []
    google_id_token_verifier.assert_not_awaited()


@pytest.mark.parametrize(
    ("first_flow", "second_flow"),
    [("id-token", "code"), ("code", "id-token")],
)
def test_google_routes_share_the_client_ip_counter(
    auth_client_factory,
    test_config,
    monkeypatch,
    google_id_token_verifier,
    first_flow,
    second_flow,
):
    google_id_token_verifier.side_effect = GoogleIdentityError(GOOGLE_ID_TOKEN_INVALID)
    _mock_code_exchange(monkeypatch)
    client = _client(
        auth_client_factory,
        test_config,
        login_rate_limit_max_failed_by_ip=1,
    )

    first = _sign_in(client, first_flow)
    second = _sign_in(client, second_flow)

    _assert_error(first, 400, GOOGLE_ID_TOKEN_INVALID)
    _assert_rate_limited(
        second,
        detail=test_config.auth.login_rate_limit_detail,
        window_seconds=test_config.auth.login_rate_limit_window_seconds,
    )


@pytest.mark.parametrize("flow", FLOWS)
async def test_successful_google_sign_in_does_not_count_as_a_failed_attempt(
    auth_client_factory,
    test_config,
    test_user,
    monkeypatch,
    google_id_token_verifier,
    flow,
):
    google_id_token_verifier.return_value = google_identity(email=test_user.email)
    _mock_code_exchange(monkeypatch)
    client = _client(
        auth_client_factory,
        test_config,
        login_rate_limit_max_failed_by_ip=1,
    )

    statuses = [_sign_in(client, flow).status_code for _ in range(3)]

    assert statuses == [200, 200, 200]

    # The counter is still empty: one rejected credential is admitted, the next is not.
    google_id_token_verifier.return_value = None
    google_id_token_verifier.side_effect = GoogleIdentityError(GOOGLE_ID_TOKEN_INVALID)
    assert _sign_in(client, flow).status_code == 400
    assert _sign_in(client, flow).status_code == 429


@pytest.mark.parametrize("flow", FLOWS)
async def test_unregistered_google_account_is_rejected_and_counted_on_both_routes(
    auth_client_factory,
    test_config,
    monkeypatch,
    google_id_token_verifier,
    flow,
):
    google_id_token_verifier.return_value = google_identity(email="unknown@example.com")
    _mock_code_exchange(monkeypatch)
    client = _client(
        auth_client_factory,
        test_config,
        login_rate_limit_max_failed_by_ip=1,
    )

    first = _sign_in(client, flow)
    second = _sign_in(client, flow)

    _assert_error(first, 403, GOOGLE_ACCOUNT_NOT_REGISTERED)
    assert second.status_code == 429


@pytest.mark.parametrize("flow", FLOWS)
async def test_inactive_google_account_is_rejected_and_counted_on_both_routes(
    auth_client_factory,
    test_config,
    test_user,
    async_db_test,
    monkeypatch,
    google_id_token_verifier,
    flow,
):
    test_user.is_active = False
    await async_db_test.commit()
    google_id_token_verifier.return_value = google_identity(email=test_user.email)
    _mock_code_exchange(monkeypatch)
    client = _client(
        auth_client_factory,
        test_config,
        login_rate_limit_max_failed_by_ip=1,
    )

    first = _sign_in(client, flow)
    second = _sign_in(client, flow)

    _assert_error(first, 403, GOOGLE_ACCOUNT_INACTIVE)
    assert second.status_code == 429


@pytest.mark.parametrize("flow", FLOWS)
async def test_google_route_provisions_with_the_profile_signup_role(
    auth_client_factory,
    test_config,
    monkeypatch,
    google_id_token_verifier,
    flow,
):
    google_id_token_verifier.return_value = google_identity(email="new-google@example.com")
    _mock_code_exchange(monkeypatch)
    client = _client(
        auth_client_factory,
        test_config,
        profile_overrides={"allow_signup": True, "signup_role": "visitor"},
    )

    response = _sign_in(client, flow)

    assert response.status_code == 200
    me = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {response.json()['access_token']}"},
    )
    assert me.status_code == 200
    assert me.json()["email"] == "new-google@example.com"
    assert me.json()["role"] == "visitor"
    assert me.json()["tenant"] == "default"
