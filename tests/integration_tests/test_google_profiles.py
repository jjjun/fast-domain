"""Integration tests for per-mount Google signup profiles."""

import httpx
from sqlalchemy import select

from fast_domain.auth.config import GoogleSignupProfile
from fast_domain.auth.models import User
from fast_domain.testing import mock_google_token_endpoint
from tests.integration_tests._google_helpers import (
    _configured_google_profile_client,
    _google_identity,
)


async def test_google_signup_profiles_provision_different_roles(
    auth_client_factory,
    test_config,
    async_db_test,
    google_id_token_verifier,
):
    google_id_token_verifier.side_effect = lambda *_args, client_id, **_kwargs: _google_identity(
        subject=f"{client_id}-subject",
        email=f"{client_id}@example.com",
    )
    client = _configured_google_profile_client(
        auth_client_factory,
        test_config,
        profiles=[
            GoogleSignupProfile(
                path="/first/auth/google",
                allow_signup=True,
                signup_role="first-role",
                client_id="first-client",
            ),
            GoogleSignupProfile(
                path="/second/auth/google",
                allow_signup=True,
                signup_role="second-role",
                client_id="second-client",
            ),
        ],
    )

    first = client.post("/first/auth/google", json={"id_token": "credential"})
    second = client.post("/second/auth/google", json={"id_token": "credential"})

    assert first.status_code == 200
    assert second.status_code == 200
    users = (
        await async_db_test.scalars(
            select(User).where(
                User.email.in_(
                    ["first-client@example.com", "second-client@example.com"]
                )
            )
        )
    ).all()
    assert {user.email: user.role for user in users} == {
        "first-client@example.com": "first-role",
        "second-client@example.com": "second-role",
    }


async def test_google_signup_profile_existing_user_keeps_account_role(
    auth_client_factory,
    test_config,
    test_user,
    async_db_test,
    monkeypatch,
    google_id_token_verifier,
):
    test_user.role = "existing-role"
    await async_db_test.commit()

    google_id_token_verifier.return_value = _google_identity(email=test_user.email)
    client = _configured_google_profile_client(
        auth_client_factory,
        test_config,
        profiles=[
            GoogleSignupProfile(
                path="/product/auth/google",
                allow_signup=True,
                signup_role="new-user-role",
            ),
        ],
    )

    response = client.post("/product/auth/google", json={"id_token": "credential"})

    assert response.status_code == 200
    await async_db_test.refresh(test_user)
    assert test_user.role == "existing-role"


async def test_google_signup_profile_disabled_signup_allows_existing_user_sign_in(
    auth_client_factory,
    test_config,
    test_user,
    monkeypatch,
    google_id_token_verifier,
):
    google_id_token_verifier.return_value = _google_identity(email=test_user.email)
    client = _configured_google_profile_client(
        auth_client_factory,
        test_config,
        profiles=[
            GoogleSignupProfile(
                path="/product/auth/google",
                allow_signup=False,
            ),
        ],
    )

    response = client.post("/product/auth/google", json={"id_token": "credential"})

    assert response.status_code == 200


async def test_google_profile_code_uses_secret_and_redirect_uri_overrides(
    auth_client_factory,
    test_config,
    test_user,
    monkeypatch,
    google_id_token_verifier,
):
    google_id_token_verifier.return_value = _google_identity(email=test_user.email)
    requests = mock_google_token_endpoint(
        monkeypatch,
        lambda _url, _data: httpx.Response(200, json={"id_token": "google-id-token"}),
    )
    client = _configured_google_profile_client(
        auth_client_factory,
        test_config,
        profiles=[
            GoogleSignupProfile(
                path="/product/auth/google",
                allow_signup=False,
                client_secret="profile-client-secret",
                allowed_redirect_uris=["https://product.example.com/callback"],
            )
        ],
        auth_overrides={
            "google_client_secret": "global-client-secret",
            "google_allowed_redirect_uris": ["https://global.example.com/callback"],
        },
    )

    response = client.post(
        "/product/auth/google/code",
        json={"code": "code", "redirect_uri": "https://product.example.com/callback"},
    )

    assert response.status_code == 200
    assert requests[0][1]["client_secret"] == "profile-client-secret"
    assert requests[0][1]["redirect_uri"] == "https://product.example.com/callback"
