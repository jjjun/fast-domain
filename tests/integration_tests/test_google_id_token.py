"""Integration tests for Google ID token sign-in (linking, signup, and errors)."""

from datetime import datetime, timezone
from unittest.mock import AsyncMock

import jwt
import pytest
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
    configured_google_client,
    google_identity,
)


async def test_first_google_sign_in_links_existing_user(
    auth_client_factory,
    test_config,
    test_user,
    async_db_test,
    google_id_token_verifier,
):
    google_id_token_verifier.return_value = google_identity(email="TEST@test.com")
    client = configured_google_client(auth_client_factory, test_config)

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


@pytest.mark.parametrize("allow_signup", [True, False])
async def test_google_sign_in_reclaims_registered_account_and_revokes_old_credentials(
    auth_client_factory,
    test_config,
    async_db_test,
    caplog,
    google_id_token_verifier,
    allow_signup,
):
    email = "reclaim@example.com"
    password = "local-password-123"
    other_tenant_user = User(
        email=email,
        hashed_password="other-tenant-password-hash",
        display_name="Other Tenant User",
        role="user",
        tenant="acme",
    )
    async_db_test.add(other_tenant_user)
    await async_db_test.commit()
    other_tenant_token_version = other_tenant_user.token_version

    google_id_token_verifier.return_value = google_identity(email=email)
    client = configured_google_client(
        auth_client_factory,
        test_config,
        auth_overrides={"allow_user_registration": True},
        profile_overrides={"allow_signup": allow_signup},
    )

    registration = client.post(
        "/auth/register",
        json={"email": email, "password": password, "display_name": "Registered User"},
    )
    assert registration.status_code == 201
    user = await async_db_test.scalar(
        select(User).where(User.email == email, User.tenant == "default")
    )
    assert user is not None
    assert user.is_verified is False
    old_token_version = user.token_version

    password_login = client.post(
        "/auth/login",
        data={"username": email, "password": password},
    )
    assert password_login.status_code == 200
    old_token = password_login.json()["access_token"]

    caplog.set_level("INFO", logger="fast_domain.auth.google_signin")
    google_login = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert google_login.status_code == 200
    old_password_login = client.post(
        "/auth/login",
        data={"username": email, "password": password},
    )
    assert old_password_login.status_code == 400
    old_token_response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {old_token}"},
    )
    assert old_token_response.status_code == 401
    google_token_response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {google_login.json()['access_token']}"},
    )
    assert google_token_response.status_code == 200

    await async_db_test.refresh(user)
    assert user.is_verified is True
    assert user.token_version != old_token_version
    assert user.hashed_password.startswith("$argon2id$")
    reclaim_logs = [
        record
        for record in caplog.records
        if record.name == "fast_domain.auth.google_signin"
        and record.getMessage() == "Google account reclaimed"
    ]
    assert len(reclaim_logs) == 1
    assert reclaim_logs[0].user_id == user.id
    assert reclaim_logs[0].tenant == "default"
    assert reclaim_logs[0].branch == "email_match"
    assert email not in reclaim_logs[0].getMessage()

    await async_db_test.refresh(other_tenant_user)
    assert other_tenant_user.is_verified is False
    assert other_tenant_user.hashed_password == "other-tenant-password-hash"
    assert other_tenant_user.token_version == other_tenant_token_version
    assert await async_db_test.scalar(
        select(func.count()).select_from(OAuthAccount).where(
            OAuthAccount.user_id == other_tenant_user.id
        )
    ) == 0


async def test_google_sign_in_links_verified_google_user_without_changing_credentials(
    auth_client_factory,
    test_config,
    async_db_test,
    google_id_token_verifier,
):
    email = "verified-google-user@example.com"
    google_id_token_verifier.side_effect = [
        google_identity(subject="first-google-subject", email=email),
        google_identity(subject="second-google-subject", email=email),
    ]
    client = configured_google_client(
        auth_client_factory,
        test_config,
        profile_overrides={"allow_signup": True},
    )

    first_login = client.post("/auth/google/id-token", json={"id_token": "first"})
    assert first_login.status_code == 200
    user = await async_db_test.scalar(select(User).where(User.email == email))
    assert user is not None
    original_password_hash = user.hashed_password
    original_token_version = user.token_version

    second_login = client.post("/auth/google/id-token", json={"id_token": "second"})

    assert second_login.status_code == 200
    await async_db_test.refresh(user)
    assert user.is_verified is True
    assert user.hashed_password == original_password_hash
    assert user.token_version == original_token_version
    assert await async_db_test.scalar(
        select(func.count()).select_from(OAuthAccount).where(
            OAuthAccount.user_id == user.id
        )
    ) == 2


async def test_existing_google_link_is_reused_without_duplicate(
    auth_client_factory,
    test_config,
    test_user,
    async_db_test,
    google_id_token_verifier,
):
    original_password_hash = test_user.hashed_password
    original_token_version = test_user.token_version
    original_is_verified = test_user.is_verified
    assert original_is_verified is True
    link = OAuthAccount(
        user_id=test_user.id,
        tenant="default",
        provider="google",
        subject="google-subject",
        email="old@example.com",
    )
    async_db_test.add(link)
    await async_db_test.commit()

    google_id_token_verifier.return_value = google_identity(email="new@example.com")
    client = configured_google_client(auth_client_factory, test_config)

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == 200
    await async_db_test.refresh(test_user)
    assert test_user.is_verified is original_is_verified
    assert test_user.hashed_password == original_password_hash
    assert test_user.token_version == original_token_version
    links = (
        await async_db_test.scalars(
            select(OAuthAccount).where(OAuthAccount.subject == "google-subject")
        )
    ).all()
    assert len(links) == 1
    assert links[0].email == "new@example.com"


async def test_google_sign_in_reclaims_legacy_existing_link_and_revokes_old_credentials(
    auth_client_factory,
    test_config,
    test_user,
    async_db_test,
    caplog,
    google_id_token_verifier,
):
    password = "testpass123"
    test_user.is_verified = False
    other_tenant_user = User(
        email=test_user.email,
        hashed_password="other-tenant-password-hash",
        display_name="Other Tenant User",
        role="user",
        tenant="acme",
        is_verified=False,
    )
    async_db_test.add(other_tenant_user)
    await async_db_test.commit()
    other_tenant_token_version = other_tenant_user.token_version

    client = configured_google_client(auth_client_factory, test_config)
    password_login = client.post(
        "/auth/login",
        data={"username": test_user.email, "password": password},
    )
    assert password_login.status_code == 200
    old_token = password_login.json()["access_token"]
    old_password_hash = test_user.hashed_password
    old_token_version = test_user.token_version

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

    google_id_token_verifier.return_value = google_identity(email=test_user.email)
    caplog.set_level("INFO", logger="fast_domain.auth.google_signin")

    google_login = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert google_login.status_code == 200
    assert client.post(
        "/auth/login",
        data={"username": test_user.email, "password": password},
    ).status_code == 400
    assert client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {old_token}"},
    ).status_code == 401
    assert client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {google_login.json()['access_token']}"},
    ).status_code == 200

    await async_db_test.refresh(test_user)
    assert test_user.is_verified is True
    assert test_user.hashed_password != old_password_hash
    assert test_user.token_version != old_token_version
    reclaim_logs = [
        record
        for record in caplog.records
        if record.name == "fast_domain.auth.google_signin"
        and record.getMessage() == "Google account reclaimed"
    ]
    assert len(reclaim_logs) == 1
    assert reclaim_logs[0].user_id == test_user.id
    assert reclaim_logs[0].tenant == "default"
    assert reclaim_logs[0].branch == "existing_link"
    assert "email" not in reclaim_logs[0].__dict__
    assert test_user.email not in reclaim_logs[0].getMessage()

    await async_db_test.refresh(other_tenant_user)
    assert other_tenant_user.is_verified is False
    assert other_tenant_user.hashed_password == "other-tenant-password-hash"
    assert other_tenant_user.token_version == other_tenant_token_version


async def test_linked_subject_wins_when_google_email_changes(
    auth_client_factory,
    test_config,
    test_user,
    async_db_test,
    google_id_token_verifier,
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

    google_id_token_verifier.return_value = google_identity(email="changed@example.com")
    client = configured_google_client(auth_client_factory, test_config)

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == 200
    token_payload = jwt.decode(
        response.json()["access_token"],
        options={"verify_signature": False},
    )
    assert token_payload["sub"] == str(test_user.id)


async def test_unknown_google_email_is_rejected_without_link(
    auth_client_factory,
    test_config,
    async_db_test,
    google_id_token_verifier,
):
    google_id_token_verifier.return_value = google_identity(email="unknown@example.com")
    client = configured_google_client(auth_client_factory, test_config)

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == 403
    assert response.json() == {"detail": "GOOGLE_ACCOUNT_NOT_REGISTERED"}
    assert await async_db_test.scalar(
        select(func.count()).select_from(OAuthAccount)
    ) == 0


async def test_google_sign_in_ignores_matching_link_in_another_tenant(
    auth_client_factory,
    test_config,
    async_db_test,
    google_id_token_verifier,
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

    google_id_token_verifier.return_value = google_identity(email="cross-tenant@example.com")
    client = configured_google_client(auth_client_factory, test_config)

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == 403
    assert response.json() == {"detail": "GOOGLE_ACCOUNT_NOT_REGISTERED"}


async def test_google_signup_creates_verified_user_and_link(
    auth_client_factory,
    test_config,
    async_db_test,
    google_id_token_verifier,
):
    google_id_token_verifier.return_value = google_identity(email="NEW@Example.com")
    client = configured_google_client(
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
    google_id_token_verifier,
    signup_role,
    name,
    expected_role,
    expected_display_name,
):
    google_id_token_verifier.return_value = google_identity(email="new.user@example.com", name=name)
    client = configured_google_client(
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


async def test_google_signup_repeat_sign_in_does_not_create_duplicates(
    auth_client_factory,
    test_config,
    async_db_test,
    google_id_token_verifier,
):
    google_id_token_verifier.return_value = google_identity(email="repeat@example.com")
    client = configured_google_client(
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


async def test_google_signup_recovers_when_concurrent_request_wins(
    auth_client_factory,
    test_config,
    async_db_test,
    monkeypatch,
    google_id_token_verifier,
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

    original_resolve = google_signin.resolve_google_user
    calls = 0

    async def resolve_after_stale_read(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return None, None
        return await original_resolve(*args, **kwargs)

    google_id_token_verifier.return_value = google_identity(email="race@example.com")
    monkeypatch.setattr(
        "fast_domain.auth.google_signin.resolve_google_user",
        resolve_after_stale_read,
    )
    client = configured_google_client(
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


async def test_google_signup_does_not_retry_non_unique_integrity_errors(
    auth_client_factory,
    test_config,
    monkeypatch,
    google_id_token_verifier,
):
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

    google_id_token_verifier.return_value = google_identity(email="failure@example.com")
    monkeypatch.setattr(google_signin, "resolve_google_user", resolve_no_user)
    monkeypatch.setattr(AsyncSession, "commit", fail_commit)
    client = configured_google_client(
        auth_client_factory,
        test_config,
        profile_overrides={"allow_signup": True},
    )

    with pytest.raises(IntegrityError) as exc_info:
        client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert exc_info.value is integrity_error
    assert calls == 1


@pytest.mark.parametrize(
    "reason",
    [GOOGLE_EMAIL_NOT_VERIFIED, GOOGLE_DOMAIN_NOT_ALLOWED],
)
async def test_google_verification_failure_never_creates_signup_user(
    auth_client_factory,
    test_config,
    async_db_test,
    google_id_token_verifier,
    reason,
):
    google_id_token_verifier.side_effect = GoogleIdentityError(reason)
    client = configured_google_client(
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


async def test_inactive_google_account_is_rejected(
    auth_client_factory,
    test_config,
    test_user,
    async_db_test,
    monkeypatch,
    google_id_token_verifier,
):
    test_user.is_active = False
    await async_db_test.commit()

    release_attempt = AsyncMock()
    google_id_token_verifier.return_value = google_identity()
    monkeypatch.setattr(
        "fast_domain.auth.google_signin.release_login_attempt",
        release_attempt,
    )
    client = configured_google_client(auth_client_factory, test_config)

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == 403
    assert response.json() == {"detail": "GOOGLE_ACCOUNT_INACTIVE"}
    release_attempt.assert_not_awaited()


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
    google_id_token_verifier,
    reason,
    expected_status,
):
    google_id_token_verifier.side_effect = GoogleIdentityError(reason)
    client = configured_google_client(auth_client_factory, test_config)

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == expected_status
    assert response.json() == {"detail": reason}


def test_google_jwks_unavailable_returns_503_and_releases_the_attempt(
    auth_client_factory,
    test_config,
    monkeypatch,
    google_id_token_verifier,
):
    release_attempt = AsyncMock()
    google_id_token_verifier.side_effect = GoogleIdentityError(GOOGLE_JWKS_UNAVAILABLE)
    monkeypatch.setattr(
        "fast_domain.auth.google_signin.release_login_attempt",
        release_attempt,
    )
    client = configured_google_client(auth_client_factory, test_config)

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == 503
    assert response.json() == {"detail": GOOGLE_JWKS_UNAVAILABLE}
    release_attempt.assert_awaited_once()


async def test_google_sign_in_matches_login_response_and_sets_cookies(
    auth_client_factory,
    test_config,
    test_user,
    google_id_token_verifier,
):
    google_id_token_verifier.return_value = google_identity()
    client = configured_google_client(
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
    from tests.support.auth import build_auth_app

    app = build_auth_app(auth_config={"secret_key": "google-auth-test-secret-with-32-bytes"})
    client = auth_client_factory(app)

    response = client.post("/auth/google/id-token", json={"id_token": "credential"})

    assert response.status_code == 404


async def test_google_sign_in_rate_limit_returns_retry_after(
    auth_client_factory,
    test_config,
    google_id_token_verifier,
):
    google_id_token_verifier.return_value = google_identity(email="unknown@example.com")
    client = configured_google_client(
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
