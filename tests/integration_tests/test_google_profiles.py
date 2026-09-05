"""Integration tests for per-mount Google signup profiles."""

import httpx
import pytest
from sqlalchemy import select

from fast_domain.auth.config import GoogleSignupProfile
from fast_domain.auth.models import User
from fast_domain.testing import mock_google_token_endpoint
from tests.integration_tests._google_helpers import (
    _configured_google_profile_client,
    _google_identity,
    reset_rate_limit_store,  # noqa: F401
)


@pytest.mark.asyncio
async def test_google_signup_profiles_provision_different_roles(
    auth_client_factory,
    test_config,
    async_db_test,
    monkeypatch,
):
    async def verify(*_args, client_id, **_kwargs):
        return _google_identity(
            subject=f"{client_id}-subject",
            email=f"{client_id}@example.com",
        )

    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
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


@pytest.mark.asyncio
async def test_google_signup_profile_existing_user_keeps_account_role(
    auth_client_factory,
    test_config,
    test_user,
    async_db_test,
    monkeypatch,
):
    test_user.role = "existing-role"
    await async_db_test.commit()

    async def verify(*_args, **_kwargs):
        return _google_identity(email=test_user.email)

    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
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


@pytest.mark.asyncio
async def test_google_signup_profile_disabled_signup_allows_existing_user_sign_in(
    auth_client_factory,
    test_config,
    test_user,
    monkeypatch,
):
    async def verify(*_args, **_kwargs):
        return _google_identity(email=test_user.email)

    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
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


@pytest.mark.asyncio
async def test_google_profile_code_uses_secret_and_redirect_uri_overrides(
    auth_client_factory,
    test_config,
    test_user,
    monkeypatch,
):
    async def verify(*_args, **_kwargs):
        return _google_identity(email=test_user.email)

    requests = mock_google_token_endpoint(
        monkeypatch,
        lambda _url, _data: httpx.Response(200, json={"id_token": "google-id-token"}),
    )
    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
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
