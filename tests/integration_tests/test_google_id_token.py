"""Integration tests for Google ID token sign-in (linking, signup, and errors)."""

from datetime import datetime, timezone
from unittest.mock import AsyncMock

import jwt
import pytest
from fastapi import FastAPI
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.auth import google_signin
from fast_domain.auth.google import (
    GOOGLE_DOMAIN_NOT_ALLOWED,
    GOOGLE_EMAIL_NOT_VERIFIED,
    GOOGLE_ID_TOKEN_INVALID,
    GOOGLE_JWKS_UNAVAILABLE,
    GoogleIdentityError,
)
from fast_domain.auth.models import OAuthAccount, User
from tests.integration_tests._google_helpers import (
    _configured_google_client,
    _google_identity,
    reset_rate_limit_store,  # noqa: F401
)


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
        profile_overrides={
            "allow_signup": True,
            "signup_role": " visitor ",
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
        auth_overrides={"default_user_role": "member"},
        profile_overrides={
            "allow_signup": True,
            "signup_role": signup_role,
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
        profile_overrides={"allow_signup": True},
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

    original_resolve = google_signin.resolve_google_user
    calls = 0

    async def resolve_after_stale_read(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return None, None
        return await original_resolve(*args, **kwargs)

    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
    monkeypatch.setattr(
        "fast_domain.auth.google_signin.resolve_google_user",
        resolve_after_stale_read,
    )
    client = _configured_google_client(
        auth_client_factory,
        test_config,
        profile_overrides={"allow_signup": True},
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
async def test_google_signup_does_not_retry_non_unique_integrity_errors(
    auth_client_factory,
    test_config,
    monkeypatch,
):
    async def verify(*_args, **_kwargs):
        return _google_identity(email="failure@example.com")

    calls = 0

    async def resolve_no_user(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        return None, None

    integrity_error = IntegrityError(
        "INSERT INTO auth_users ...", {}, Exception("foreign key failed")
    )

    async def fail_commit(_session):
        raise integrity_error

    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)
    monkeypatch.setattr(google_signin, "resolve_google_user", resolve_no_user)
    monkeypatch.setattr(AsyncSession, "commit", fail_commit)
    client = _configured_google_client(
        auth_client_factory,
        test_config,
        profile_overrides={"allow_signup": True},
    )

    with pytest.raises(IntegrityError) as exc_info:
        client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert exc_info.value is integrity_error
    assert calls == 1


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
        profile_overrides={"allow_signup": True},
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
        "fast_domain.auth.google_signin.record_login_failure",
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
        "fast_domain.auth.google_signin.record_login_failure",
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


def test_google_route_is_absent_without_a_configured_profile(
    auth_client_factory,
    test_config,
):
    from fast_domain.auth.api.routes import create_auth_router

    test_config.auth.enable = True
    test_config.auth.secret_key = "google-auth-test-secret-with-32-bytes"
    app = FastAPI()
    app.include_router(create_auth_router())
    client = auth_client_factory(app)

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == 404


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
