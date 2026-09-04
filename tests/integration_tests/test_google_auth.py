"""Integration tests for Google ID token sign-in."""

import logging
from datetime import datetime, timezone
from unittest.mock import AsyncMock

import httpx
import jwt
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, func, select

from fast_domain.auth.api.routes import google as google_routes
from fast_domain.auth.api.routes.google import GOOGLE_REDIRECT_URI_NOT_ALLOWED
from fast_domain.auth.config import GoogleSignupProfile
from fast_domain.auth.google import (
    GOOGLE_DOMAIN_NOT_ALLOWED,
    GOOGLE_EMAIL_NOT_VERIFIED,
    GOOGLE_ID_TOKEN_INVALID,
    GOOGLE_JWKS_UNAVAILABLE,
    GoogleIdentity,
    GoogleIdentityError,
)
from fast_domain.auth.models import OAuthAccount, User
from fast_domain.auth.rate_limit import reset_login_rate_limit_store
from fast_domain.testing import mock_google_token_endpoint


@pytest.fixture(autouse=True)
def reset_rate_limit_store():
    reset_login_rate_limit_store()
    yield
    reset_login_rate_limit_store()


def _google_identity(
    *,
    subject="google-subject",
    email="test@test.com",
    name="Test User",
):
    return GoogleIdentity(
        subject=subject,
        email=email,
        email_verified=True,
        hd=None,
        name=name,
        picture=None,
    )


def _configured_google_client(
    auth_client_factory,
    test_config,
    *,
    auth_overrides=None,
):
    from fast_domain.auth.api.routes import create_auth_router

    auth_config = {
        "secret_key": "google-auth-test-secret-with-32-bytes",
        "google_enable": True,
        "google_allow_signup": False,
        "google_allow_signup_in_production": False,
        "google_signup_role": None,
        "google_client_id": "google-client-id",
        "enable_cookie": False,
        **(auth_overrides or {}),
    }
    test_config.auth.enable = True
    for key, value in auth_config.items():
        setattr(test_config.auth, key, value)

    app = FastAPI()
    app.include_router(create_auth_router())
    return auth_client_factory(app, auth_config=auth_config)


def _configured_google_profile_client(
    auth_client_factory,
    test_config,
    *,
    profiles,
    auth_overrides=None,
):
    from fast_domain.auth.api.routes import create_auth_router

    auth_config = {
        "secret_key": "google-auth-test-secret-with-32-bytes",
        "google_enable": False,
        "google_allow_signup": False,
        "google_client_id": "global-google-client-id",
        "google_signup_profiles": profiles,
        "enable_cookie": False,
        **(auth_overrides or {}),
    }
    test_config.auth.enable = True
    for key, value in auth_config.items():
        setattr(test_config.auth, key, value)

    app = FastAPI()
    app.include_router(create_auth_router())
    return auth_client_factory(app, auth_config=auth_config)


@pytest.mark.asyncio
async def test_first_google_sign_in_links_existing_user(
    auth_client_factory,
    test_config,
    test_user,
    async_db_test,
    monkeypatch,
):
    async def verify(*_args, **_kwargs):
        return _google_identity(email="TEST@test.com")

    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
    client = _configured_google_client(auth_client_factory, test_config)

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == 200
    assert response.json()["token_type"] == "bearer"
    links = (
        await async_db_test.scalars(
            select(OAuthAccount).where(OAuthAccount.user_id == test_user.id)
        )
    ).all()
    assert len(links) == 1
    assert links[0].subject == "google-subject"
    assert links[0].email == "test@test.com"
    assert links[0].last_login_at is not None


@pytest.mark.asyncio
async def test_existing_google_link_is_reused_without_duplicate(
    auth_client_factory,
    test_config,
    test_user,
    async_db_test,
    monkeypatch,
):
    link = OAuthAccount(
        user_id=test_user.id,
        tenant="default",
        provider="google",
        subject="google-subject",
        email="old@example.com",
    )
    async_db_test.add(link)
    await async_db_test.commit()

    async def verify(*_args, **_kwargs):
        return _google_identity(email="new@example.com")

    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
    client = _configured_google_client(auth_client_factory, test_config)

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == 200
    links = (
        await async_db_test.scalars(
            select(OAuthAccount).where(OAuthAccount.subject == "google-subject")
        )
    ).all()
    assert len(links) == 1
    assert links[0].email == "new@example.com"


@pytest.mark.asyncio
async def test_linked_subject_wins_when_google_email_changes(
    auth_client_factory,
    test_config,
    test_user,
    async_db_test,
    monkeypatch,
):
    other_user = User(
        email="changed@example.com",
        hashed_password="unused",
        display_name="Other User",
        role="user",
        tenant="default",
    )
    async_db_test.add(other_user)
    await async_db_test.flush()
    async_db_test.add(
        OAuthAccount(
            user_id=test_user.id,
            tenant="default",
            provider="google",
            subject="google-subject",
            email=test_user.email,
        )
    )
    await async_db_test.commit()

    async def verify(*_args, **_kwargs):
        return _google_identity(email="changed@example.com")

    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
    client = _configured_google_client(auth_client_factory, test_config)

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == 200
    token_payload = jwt.decode(
        response.json()["access_token"],
        options={"verify_signature": False},
    )
    assert token_payload["sub"] == str(test_user.id)


@pytest.mark.asyncio
async def test_unknown_google_email_is_rejected_without_link(
    auth_client_factory,
    test_config,
    async_db_test,
    monkeypatch,
):
    async def verify(*_args, **_kwargs):
        return _google_identity(email="unknown@example.com")

    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
    client = _configured_google_client(auth_client_factory, test_config)

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == 403
    assert response.json() == {"detail": "GOOGLE_ACCOUNT_NOT_REGISTERED"}
    assert await async_db_test.scalar(
        select(func.count()).select_from(OAuthAccount)
    ) == 0


@pytest.mark.asyncio
async def test_google_sign_in_ignores_matching_link_in_another_tenant(
    auth_client_factory,
    test_config,
    async_db_test,
    monkeypatch,
):
    other_tenant_user = User(
        email="cross-tenant@example.com",
        hashed_password="unused",
        display_name="Other Tenant User",
        role="user",
        tenant="acme",
    )
    async_db_test.add(other_tenant_user)
    await async_db_test.flush()
    async_db_test.add(
        OAuthAccount(
            user_id=other_tenant_user.id,
            tenant="acme",
            provider="google",
            subject="google-subject",
            email="cross-tenant@example.com",
        )
    )
    await async_db_test.commit()

    async def verify(*_args, **_kwargs):
        return _google_identity(email="cross-tenant@example.com")

    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
    client = _configured_google_client(auth_client_factory, test_config)

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == 403
    assert response.json() == {"detail": "GOOGLE_ACCOUNT_NOT_REGISTERED"}


@pytest.mark.asyncio
async def test_google_signup_creates_verified_user_and_link(
    auth_client_factory,
    test_config,
    async_db_test,
    monkeypatch,
):
    async def verify(*_args, **_kwargs):
        return _google_identity(email="NEW@Example.com")

    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
    client = _configured_google_client(
        auth_client_factory,
        test_config,
        auth_overrides={
            "google_allow_signup": True,
            "google_signup_role": " visitor ",
        },
    )

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == 200
    assert response.json()["token_type"] == "bearer"
    user = await async_db_test.scalar(select(User).where(User.email == "new@example.com"))
    assert user is not None
    assert user.display_name == "Test User"
    assert user.role == "visitor"
    assert user.is_active is True
    assert user.is_superuser is False
    assert user.is_verified is True
    assert user.avatar_url is None
    assert user.hashed_password.startswith("$argon2id$")
    links = (
        await async_db_test.scalars(
            select(OAuthAccount).where(OAuthAccount.user_id == user.id)
        )
    ).all()
    assert len(links) == 1
    assert links[0].subject == "google-subject"
    assert links[0].email == "new@example.com"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("signup_role", "name", "expected_role", "expected_display_name"),
    [
        (None, "Test User", "member", "Test User"),
        (None, None, "member", "new.user"),
    ],
)
async def test_google_signup_uses_role_and_display_name_fallbacks(
    auth_client_factory,
    test_config,
    async_db_test,
    monkeypatch,
    signup_role,
    name,
    expected_role,
    expected_display_name,
):
    async def verify(*_args, **_kwargs):
        return _google_identity(email="new.user@example.com", name=name)

    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
    client = _configured_google_client(
        auth_client_factory,
        test_config,
        auth_overrides={
            "default_user_role": "member",
            "google_allow_signup": True,
            "google_signup_role": signup_role,
        },
    )

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == 200
    user = await async_db_test.scalar(
        select(User).where(User.email == "new.user@example.com")
    )
    assert user is not None
    assert user.role == expected_role
    assert user.display_name == expected_display_name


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
async def test_google_signup_profile_allows_existing_user_with_normalized_role(
    auth_client_factory,
    test_config,
    test_user,
    async_db_test,
    monkeypatch,
):
    test_user.role = " product-user "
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
                allow_signup=False,
                sign_in_roles=frozenset({" product-user "}),
            ),
        ],
    )

    response = client.post("/product/auth/google", json={"id_token": "credential"})

    assert response.status_code == 200


@pytest.mark.asyncio
async def test_google_signup_profile_rejects_disallowed_existing_user_without_side_effects(
    auth_client_factory,
    test_config,
    test_user,
    async_db_test,
    monkeypatch,
):
    test_user.role = "Product-User"
    await async_db_test.commit()

    async def verify(*_args, **_kwargs):
        return _google_identity(email=test_user.email)

    record_failure = AsyncMock()
    record_success = AsyncMock()
    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
    monkeypatch.setattr(
        "fast_domain.auth.api.routes.google.record_login_failure",
        record_failure,
    )
    monkeypatch.setattr(
        "fast_domain.auth.api.routes.google.record_login_success",
        record_success,
    )
    client = _configured_google_profile_client(
        auth_client_factory,
        test_config,
        profiles=[
            GoogleSignupProfile(
                path="/product/auth/google",
                allow_signup=False,
                sign_in_roles=frozenset({"product-user"}),
            ),
        ],
    )

    response = client.post("/product/auth/google", json={"id_token": "credential"})

    assert response.status_code == 403
    assert response.json() == {"detail": "GOOGLE_ACCOUNT_ROLE_NOT_ALLOWED"}
    assert await async_db_test.scalar(
        select(func.count()).select_from(OAuthAccount)
    ) == 0
    record_failure.assert_not_awaited()
    record_success.assert_not_awaited()


@pytest.mark.asyncio
async def test_google_signup_repeat_sign_in_does_not_create_duplicates(
    auth_client_factory,
    test_config,
    async_db_test,
    monkeypatch,
):
    async def verify(*_args, **_kwargs):
        return _google_identity(email="repeat@example.com")

    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
    client = _configured_google_client(
        auth_client_factory,
        test_config,
        auth_overrides={"google_allow_signup": True},
    )

    first = client.post("/auth/google/id-token", json={"id_token": "credential"})
    second = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert first.status_code == 200
    assert second.status_code == 200
    assert await async_db_test.scalar(select(func.count()).select_from(User)) == 1
    assert await async_db_test.scalar(
        select(func.count()).select_from(OAuthAccount)
    ) == 1


@pytest.mark.asyncio
async def test_google_signup_recovers_when_concurrent_request_wins(
    auth_client_factory,
    test_config,
    async_db_test,
    monkeypatch,
):
    winner = User(
        email="race@example.com",
        hashed_password="unused",
        display_name="Race Winner",
        role="user",
        tenant="default",
    )
    async_db_test.add(winner)
    await async_db_test.flush()
    async_db_test.add(
        OAuthAccount(
            user_id=winner.id,
            tenant="default",
            provider="google",
            subject="google-subject",
            email=winner.email,
        )
    )
    await async_db_test.commit()
    async_db_test.expunge_all()

    async def verify(*_args, **_kwargs):
        return _google_identity(email="race@example.com")

    original_resolve = google_routes._resolve_google_user
    calls = 0

    async def resolve_after_stale_read(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return None, None
        return await original_resolve(*args, **kwargs)

    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
    monkeypatch.setattr(
        "fast_domain.auth.api.routes.google._resolve_google_user",
        resolve_after_stale_read,
    )
    client = _configured_google_client(
        auth_client_factory,
        test_config,
        auth_overrides={"google_allow_signup": True},
    )

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == 200
    assert calls == 2
    assert await async_db_test.scalar(select(func.count()).select_from(User)) == 1
    assert await async_db_test.scalar(
        select(func.count()).select_from(OAuthAccount)
    ) == 1
    await async_db_test.execute(delete(OAuthAccount))
    await async_db_test.execute(delete(User))
    await async_db_test.commit()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reason",
    [GOOGLE_EMAIL_NOT_VERIFIED, GOOGLE_DOMAIN_NOT_ALLOWED],
)
async def test_google_verification_failure_never_creates_signup_user(
    auth_client_factory,
    test_config,
    async_db_test,
    monkeypatch,
    reason,
):
    async def verify(*_args, **_kwargs):
        raise GoogleIdentityError(reason)

    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
    client = _configured_google_client(
        auth_client_factory,
        test_config,
        auth_overrides={"google_allow_signup": True},
    )

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == 403
    assert await async_db_test.scalar(select(func.count()).select_from(User)) == 0
    assert await async_db_test.scalar(
        select(func.count()).select_from(OAuthAccount)
    ) == 0


@pytest.mark.asyncio
async def test_inactive_google_account_is_rejected(
    auth_client_factory,
    test_config,
    test_user,
    async_db_test,
    monkeypatch,
):
    test_user.is_active = False
    await async_db_test.commit()

    async def verify(*_args, **_kwargs):
        return _google_identity()

    record_failure = AsyncMock()
    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
    monkeypatch.setattr(
        "fast_domain.auth.api.routes.google.record_login_failure",
        record_failure,
    )
    client = _configured_google_client(auth_client_factory, test_config)

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == 403
    assert response.json() == {"detail": "GOOGLE_ACCOUNT_INACTIVE"}
    record_failure.assert_awaited_once()


@pytest.mark.parametrize(
    ("reason", "expected_status"),
    [
        (GOOGLE_ID_TOKEN_INVALID, 400),
        (GOOGLE_EMAIL_NOT_VERIFIED, 403),
        (GOOGLE_DOMAIN_NOT_ALLOWED, 403),
    ],
)
def test_google_identity_error_reason_maps_to_api_response(
    auth_client_factory,
    test_config,
    monkeypatch,
    reason,
    expected_status,
):
    async def verify(*_args, **_kwargs):
        raise GoogleIdentityError(reason)

    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
    client = _configured_google_client(auth_client_factory, test_config)

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == expected_status
    assert response.json() == {"detail": reason}


def test_google_jwks_unavailable_returns_503_without_recording_failure(
    auth_client_factory,
    test_config,
    monkeypatch,
):
    async def verify(*_args, **_kwargs):
        raise GoogleIdentityError(GOOGLE_JWKS_UNAVAILABLE)

    record_failure = AsyncMock()
    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
    monkeypatch.setattr(
        "fast_domain.auth.api.routes.google.record_login_failure",
        record_failure,
    )
    client = _configured_google_client(auth_client_factory, test_config)

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == 503
    assert response.json() == {"detail": GOOGLE_JWKS_UNAVAILABLE}
    record_failure.assert_not_awaited()


@pytest.mark.asyncio
async def test_google_sign_in_matches_login_response_and_sets_cookies(
    auth_client_factory,
    test_config,
    test_user,
    monkeypatch,
):
    async def verify(*_args, **_kwargs):
        return _google_identity()

    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
    client = _configured_google_client(
        auth_client_factory,
        test_config,
        auth_overrides={"enable_cookie": True, "cookie_secure": False},
    )

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == 200
    data = response.json()
    assert set(data) == {
        "access_token",
        "token_type",
        "expires_in",
        "expires_at",
        "csrf_token",
    }
    assert data["expires_in"] > 0
    assert datetime.fromisoformat(data["expires_at"].replace("Z", "+00:00")) > datetime.now(
        timezone.utc
    )
    assert data["csrf_token"]
    assert client.cookies.get(test_config.auth.cookie_name) == data["access_token"]
    assert client.cookies.get(test_config.auth.csrf_cookie_name) == data["csrf_token"]


def test_google_route_is_absent_when_disabled(
    auth_client_factory,
    test_config,
):
    from fast_domain.auth.api.routes import create_auth_router

    test_config.auth.enable = True
    test_config.auth.secret_key = "google-auth-test-secret-with-32-bytes"
    test_config.auth.google_enable = False
    app = FastAPI()
    app.include_router(create_auth_router())
    client = auth_client_factory(app)

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == 404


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


@pytest.mark.asyncio
async def test_google_sign_in_rate_limit_returns_retry_after(
    auth_client_factory,
    test_config,
    monkeypatch,
):
    async def verify(*_args, **_kwargs):
        return _google_identity(email="unknown@example.com")

    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
    client = _configured_google_client(
        auth_client_factory,
        test_config,
        auth_overrides={"login_rate_limit_max_failed_by_ip": 1},
    )
    first = client.post("/auth/google/id-token", json={"id_token": "credential"})

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert first.status_code == 403
    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) >= 1
    assert response.json()["retry_after"] >= 1
