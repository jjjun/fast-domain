"""Integration tests for admin and self-service auth user deletion."""

from __future__ import annotations

import time

import jwt
import pytest
from sqlalchemy import delete

from fast_domain.auth.backend import get_jwt_strategy
from fast_domain.auth.config import TenantMount
from fast_domain.auth.csrf import CSRF_HEADER_NAME, issue_csrf_token
from fast_domain.auth.jwt import TOKEN_IAT_FUTURE_LEEWAY_SECONDS
from fast_domain.auth.models import User
from fast_domain.testing import authenticated_request
from tests.fixtures.test_models.user_owned_row import UserOwnedRow
from tests.support.auth import build_auth_app


@pytest.fixture
def reset_user_deletion_hooks(monkeypatch):
    from fast_domain.auth import deletion

    monkeypatch.setattr(deletion, "_user_deletion_hooks", [])
    monkeypatch.setattr(deletion, "_configured_user_deletion_hooks", [])
    monkeypatch.setattr(deletion, "_configured_hook_paths", None)


def make_auth_client(auth_client_factory, auth_config=None, *, middleware=None):
    auth_config = {"allow_user_registration": True, **(auth_config or {})}
    app = build_auth_app(auth_config=auth_config, middleware=middleware)
    return auth_client_factory(app, auth_config=auth_config)


def test_invalid_configured_deletion_hook_fails_router_setup(
    auth_client_factory,
    reset_user_deletion_hooks,
):
    with pytest.raises(ValueError, match="expected 'module:function'"):
        make_auth_client(auth_client_factory, {"user_deletion_hooks": ["invalid-hook-path"]})


async def _add_owned_row(async_db_test, user_id):
    row = UserOwnedRow(user_id=user_id)
    async_db_test.add(row)
    await async_db_test.commit()
    return row.id


async def create_user(client, async_db_test, *, email, role="user", tenant="default"):
    from tests.factories import UserFactory

    user = UserFactory.with_password(
        "testpass123",
        email=email,
        role=role,
        tenant=tenant,
    )
    async_db_test.add(user)
    await async_db_test.commit()
    await async_db_test.refresh(user)

    base_path = "/auth" if tenant == "default" else f"/{tenant}/auth"
    login_response = client.post(
        f"{base_path}/login",
        data={"username": email, "password": "testpass123"},
    )
    assert login_response.status_code == 200
    return {
        "user": {"id": user.id, "role": user.role},
        "access_token": login_response.json()["access_token"],
        "csrf_token": login_response.json()["csrf_token"],
    }


async def test_admin_delete_is_blocked_by_unhandled_user_reference(
    auth_client_factory,
    async_db_test,
    reset_user_deletion_hooks,
):
    client = make_auth_client(auth_client_factory)
    admin = await create_user(client, async_db_test, email="delete-admin@example.com", role="admin")
    victim = await create_user(client, async_db_test, email="blocked-user@example.com")
    row_id = await _add_owned_row(async_db_test, victim["user"]["id"])
    await async_db_test.begin_nested()

    response = authenticated_request(
        client,
        "DELETE",
        f"/auth/admin/users/{victim['user']['id']}",
        admin["access_token"],
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "USER_DELETE_BLOCKED_BY_REFERENCES"
    assert await async_db_test.get(User, victim["user"]["id"]) is not None
    assert await async_db_test.get(UserOwnedRow, row_id) is not None


async def test_admin_delete_runs_sync_and_async_configured_hooks_in_order(
    auth_client_factory,
    async_db_test,
    reset_user_deletion_hooks,
):
    from tests.fixtures.user_deletion_hooks import HOOK_EVENTS

    HOOK_EVENTS.clear()
    client = make_auth_client(
        auth_client_factory,
        {
            "user_deletion_hooks": [
                "tests.fixtures.user_deletion_hooks:delete_user_owned_rows",
                "tests.fixtures.user_deletion_hooks:record_async_user_deletion",
            ]
        },
    )
    admin = await create_user(client, async_db_test, email="hook-admin@example.com", role="admin")
    victim = await create_user(client, async_db_test, email="hooked-user@example.com")
    row_id = await _add_owned_row(async_db_test, victim["user"]["id"])

    response = authenticated_request(
        client,
        "DELETE",
        f"/auth/admin/users/{victim['user']['id']}",
        admin["access_token"],
    )

    assert response.status_code == 204
    assert await async_db_test.get(User, victim["user"]["id"]) is None
    assert await async_db_test.get(UserOwnedRow, row_id) is None
    assert HOOK_EVENTS == [("sync", victim["user"]["id"]), ("async", victim["user"]["id"])]


async def test_vetoing_user_deletion_hook_preserves_user(
    auth_client_factory,
    async_db_test,
    reset_user_deletion_hooks,
):
    from fast_domain.auth.deletion import (
        UserDeletionVetoed,
        register_user_deletion_hook,
    )

    client = make_auth_client(auth_client_factory)
    admin = await create_user(client, async_db_test, email="veto-admin@example.com", role="admin")
    victim = await create_user(client, async_db_test, email="vetoed-user@example.com")

    def veto_deletion(session, user):
        raise UserDeletionVetoed("The account owns protected data.")

    register_user_deletion_hook(veto_deletion)
    await async_db_test.begin_nested()
    response = authenticated_request(
        client,
        "DELETE",
        f"/auth/admin/users/{victim['user']['id']}",
        admin["access_token"],
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "USER_DELETION_VETOED"
    assert await async_db_test.get(User, victim["user"]["id"]) is not None


async def test_failing_user_deletion_hook_rolls_back_changes(
    auth_client_factory,
    async_db_test,
    reset_user_deletion_hooks,
):
    from fast_domain.auth.deletion import register_user_deletion_hook

    client = make_auth_client(auth_client_factory)
    admin = await create_user(client, async_db_test, email="failure-admin@example.com", role="admin")
    victim = await create_user(client, async_db_test, email="failed-user@example.com")
    row_id = await _add_owned_row(async_db_test, victim["user"]["id"])

    def delete_then_fail(session, user):
        session.execute(delete(UserOwnedRow).where(UserOwnedRow.user_id == user.id))
        raise RuntimeError("hook failed")

    register_user_deletion_hook(delete_then_fail)
    await async_db_test.begin_nested()
    with pytest.raises(RuntimeError, match="hook failed"):
        authenticated_request(
            client,
            "DELETE",
            f"/auth/admin/users/{victim['user']['id']}",
            admin["access_token"],
        )

    assert await async_db_test.get(User, victim["user"]["id"]) is not None
    assert await async_db_test.get(UserOwnedRow, row_id) is not None


def test_delete_me_is_not_mounted_without_opt_in(auth_client_factory, reset_user_deletion_hooks):
    client = make_auth_client(auth_client_factory)

    response = client.delete("/auth/me")

    assert response.status_code == 405
    assert "GET" in response.headers["allow"]


async def test_opted_in_self_deletion_is_blocked_by_unhandled_user_reference(
    auth_client_factory,
    async_db_test,
    reset_user_deletion_hooks,
):
    mount = TenantMount(
        tenant="self-block",
        base_path="/self-block/auth",
        allow_user_registration=True,
        allow_user_registration_in_production=True,
        allow_self_deletion=True,
    )
    client = make_auth_client(auth_client_factory, {"tenant_mounts": [mount]})
    user = await create_user(
        client,
        async_db_test,
        email="self-block@example.com",
        tenant="self-block",
    )
    row_id = await _add_owned_row(async_db_test, user["user"]["id"])
    await async_db_test.begin_nested()

    response = authenticated_request(
        client,
        "DELETE",
        "/self-block/auth/me",
        user["access_token"],
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "USER_DELETE_BLOCKED_BY_REFERENCES"
    assert await async_db_test.get(User, user["user"]["id"]) is not None
    assert await async_db_test.get(UserOwnedRow, row_id) is not None


async def test_opted_in_mount_self_deletion_clears_cookies_and_rejects_old_token(
    auth_client_factory,
    async_db_test,
    reset_user_deletion_hooks,
    caplog,
):
    from fast_domain import configure_middleware
    from fast_domain.auth.csrf import CSRF_HEADER_NAME
    from tests.fixtures.user_deletion_hooks import HOOK_EVENTS

    HOOK_EVENTS.clear()
    mount = TenantMount(
        tenant="self-delete",
        base_path="/self-delete/auth",
        allow_user_registration=True,
        allow_user_registration_in_production=True,
        allow_self_deletion=True,
    )
    client = make_auth_client(
        auth_client_factory,
        {
            "tenant_mounts": [mount],
            "csrf_trusted_origins": ["https://app.example.test"],
            "user_deletion_hooks": [
                "tests.fixtures.user_deletion_hooks:delete_user_owned_rows",
            ],
        },
        middleware=configure_middleware,
    )
    user = await create_user(
        client,
        async_db_test,
        email="self-delete@example.com",
        tenant="self-delete",
    )
    row_id = await _add_owned_row(async_db_test, user["user"]["id"])

    missing_csrf = client.delete(
        "/self-delete/auth/me",
        headers={"Origin": "https://app.example.test"},
    )
    assert missing_csrf.status_code == 403
    assert await async_db_test.get(User, user["user"]["id"]) is not None

    with caplog.at_level("INFO", logger="fast_domain.auth.deletion"):
        response = client.delete(
            "/self-delete/auth/me",
            headers={
                "Origin": "https://app.example.test",
                CSRF_HEADER_NAME: user["csrf_token"],
            },
        )

    assert response.status_code == 204
    assert await async_db_test.get(UserOwnedRow, row_id) is None
    assert HOOK_EVENTS == [("sync", user["user"]["id"])]
    deletion_log = next(
        record.message for record in caplog.records if "Deleted auth user" in record.message
    )
    assert f"user_id={user['user']['id']}" in deletion_log
    assert "tenant=self-delete" in deletion_log
    assert f"actor_id={user['user']['id']}" in deletion_log
    assert "self-delete@example.com" not in deletion_log
    set_cookie_headers = response.headers.get_list("set-cookie")
    assert any(header.startswith("self-delete_access_token=") for header in set_cookie_headers)
    assert any(header.startswith("self-delete_csrf_token=") for header in set_cookie_headers)
    assert any(header.startswith("self-delete_login_device_cookie=") for header in set_cookie_headers)
    assert any(
        "path=/self-delete/auth/login" in header.lower()
        for header in set_cookie_headers
        if header.startswith("self-delete_login_device_cookie=")
    )
    assert client.cookies.get("self-delete_access_token") is None
    assert client.cookies.get("self-delete_csrf_token") is None
    assert client.cookies.get("self-delete_login_device_cookie") is None
    stale_response = authenticated_request(
        client,
        "GET",
        "/self-delete/auth/me",
        user["access_token"],
    )
    assert stale_response.status_code == 401


async def test_admin_cannot_self_delete_through_opted_in_default_mount(
    auth_client_factory,
    async_db_test,
    reset_user_deletion_hooks,
):
    client = make_auth_client(auth_client_factory, {"allow_self_deletion": True})
    admin = await create_user(
        client,
        async_db_test,
        email="self-delete-admin@example.com",
        role="admin",
    )

    response = authenticated_request(
        client,
        "DELETE",
        "/auth/me",
        admin["access_token"],
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "ADMIN_SELF_DELETE_NOT_ALLOWED"


SELF_DELETE_BASE_PATH = "/self-delete/auth"
SELF_DELETE_ORIGIN = "https://app.example.test"
SELF_DELETION_HOOK = "tests.fixtures.user_deletion_hooks:delete_user_owned_rows"


async def _mint_token(async_db_test, user_id, tenant, *, issued_seconds_ago=0, with_iat=True):
    """Re-sign a fresh token with a chosen ``iat`` and an unexpired ``exp``."""
    user = await async_db_test.get(User, user_id)
    strategy = get_jwt_strategy(tenant)
    claims = jwt.decode(await strategy.write_token(user), options={"verify_signature": False})
    if with_iat:
        claims["iat"] = int(time.time()) - issued_seconds_ago
    else:
        del claims["iat"]
    return jwt.encode(claims, strategy.encode_key, algorithm=strategy.algorithm)


def _delete_me(client, base_path, *, bearer=None, cookies=None, headers=None):
    """Send ``DELETE {base_path}/me`` presenting only the given tokens."""
    client.cookies.clear()
    for name, value in (cookies or {}).items():
        client.cookies.set(name, value)
    request_headers = dict(headers or {})
    if bearer is not None:
        request_headers["Authorization"] = f"Bearer {bearer}"
    return client.delete(f"{base_path}/me", headers=request_headers)


async def make_self_delete_client(
    auth_client_factory,
    async_db_test,
    *,
    email="self-delete@example.com",
    max_token_age_seconds=None,
    auth_config=None,
    middleware=None,
):
    mount = TenantMount(
        tenant="self-delete",
        base_path=SELF_DELETE_BASE_PATH,
        allow_user_registration=True,
        allow_user_registration_in_production=True,
        allow_self_deletion=True,
        self_deletion_max_token_age_seconds=max_token_age_seconds,
    )
    client = make_auth_client(
        auth_client_factory,
        {"tenant_mounts": [mount], **(auth_config or {})},
        middleware=middleware,
    )
    user = await create_user(client, async_db_test, email=email, tenant="self-delete")
    return client, user


async def _assert_account_intact(async_db_test, user_id, row_id, hook_events):
    assert await async_db_test.get(User, user_id) is not None
    assert await async_db_test.get(UserOwnedRow, row_id) is not None
    assert hook_events == []


@pytest.mark.parametrize(
    ("issued_seconds_ago", "with_iat"),
    [
        pytest.param(601, True, id="older-than-default-window"),
        pytest.param(0, False, id="missing-iat"),
    ],
)
async def test_self_deletion_rejects_token_without_recent_iat(
    auth_client_factory,
    async_db_test,
    reset_user_deletion_hooks,
    issued_seconds_ago,
    with_iat,
):
    from tests.fixtures.user_deletion_hooks import HOOK_EVENTS

    HOOK_EVENTS.clear()
    client, user = await make_self_delete_client(
        auth_client_factory,
        async_db_test,
        auth_config={"user_deletion_hooks": [SELF_DELETION_HOOK]},
    )
    row_id = await _add_owned_row(async_db_test, user["user"]["id"])
    token = await _mint_token(
        async_db_test,
        user["user"]["id"],
        "self-delete",
        issued_seconds_ago=issued_seconds_ago,
        with_iat=with_iat,
    )

    response = _delete_me(client, SELF_DELETE_BASE_PATH, bearer=token)

    assert response.status_code == 403
    assert response.json()["detail"] == "REAUTHENTICATION_REQUIRED"
    assert response.headers.get_list("set-cookie") == []
    await _assert_account_intact(async_db_test, user["user"]["id"], row_id, HOOK_EVENTS)


async def test_self_deletion_rejects_token_issued_in_the_future(
    auth_client_factory,
    async_db_test,
    reset_user_deletion_hooks,
):
    client, user = await make_self_delete_client(auth_client_factory, async_db_test)
    token = await _mint_token(
        async_db_test,
        user["user"]["id"],
        "self-delete",
        issued_seconds_ago=-(TOKEN_IAT_FUTURE_LEEWAY_SECONDS + 60),
    )

    response = _delete_me(client, SELF_DELETE_BASE_PATH, bearer=token)

    # PyJWT already refuses a future iat while decoding, so the request may fail
    # authentication (401) before the route's own leeway check (403) runs.
    assert response.status_code in {401, 403}
    assert await async_db_test.get(User, user["user"]["id"]) is not None


async def test_self_deletion_accepts_token_issued_inside_the_window(
    auth_client_factory,
    async_db_test,
    reset_user_deletion_hooks,
):
    from tests.fixtures.user_deletion_hooks import HOOK_EVENTS

    HOOK_EVENTS.clear()
    client, user = await make_self_delete_client(
        auth_client_factory,
        async_db_test,
        auth_config={"user_deletion_hooks": [SELF_DELETION_HOOK]},
    )
    row_id = await _add_owned_row(async_db_test, user["user"]["id"])
    token = await _mint_token(
        async_db_test, user["user"]["id"], "self-delete", issued_seconds_ago=500
    )

    response = _delete_me(client, SELF_DELETE_BASE_PATH, bearer=token)

    assert response.status_code == 204
    assert await async_db_test.get(User, user["user"]["id"]) is None
    assert await async_db_test.get(UserOwnedRow, row_id) is None
    assert HOOK_EVENTS == [("sync", user["user"]["id"])]


@pytest.mark.parametrize(
    ("mount_max_age", "issued_seconds_ago", "expected_status"),
    [
        pytest.param(3600, 1800, 204, id="mount-override-extends-window"),
        pytest.param(60, 120, 403, id="mount-override-shortens-window"),
        pytest.param(None, 800, 204, id="inherits-auth-config-inside-window"),
        pytest.param(None, 1000, 403, id="inherits-auth-config-outside-window"),
    ],
)
async def test_self_deletion_window_comes_from_mount_override_or_auth_config(
    auth_client_factory,
    async_db_test,
    reset_user_deletion_hooks,
    mount_max_age,
    issued_seconds_ago,
    expected_status,
):
    client, user = await make_self_delete_client(
        auth_client_factory,
        async_db_test,
        max_token_age_seconds=mount_max_age,
        auth_config={"self_deletion_max_token_age_seconds": 900},
    )
    token = await _mint_token(
        async_db_test,
        user["user"]["id"],
        "self-delete",
        issued_seconds_ago=issued_seconds_ago,
    )

    response = _delete_me(client, SELF_DELETE_BASE_PATH, bearer=token)

    assert response.status_code == expected_status
    deleted = await async_db_test.get(User, user["user"]["id"]) is None
    assert deleted is (expected_status == 204)


@pytest.mark.parametrize("transport", ["bearer", "cookie"])
@pytest.mark.parametrize(
    ("issued_seconds_ago", "expected_status"),
    [
        pytest.param(0, 204, id="fresh-token"),
        pytest.param(3600, 403, id="stale-token"),
    ],
)
async def test_self_deletion_freshness_applies_to_bearer_and_cookie_tokens(
    auth_client_factory,
    async_db_test,
    reset_user_deletion_hooks,
    transport,
    issued_seconds_ago,
    expected_status,
):
    from fast_domain import configure_middleware

    client, user = await make_self_delete_client(
        auth_client_factory,
        async_db_test,
        auth_config={"csrf_trusted_origins": [SELF_DELETE_ORIGIN]},
        middleware=configure_middleware,
    )
    token = await _mint_token(
        async_db_test,
        user["user"]["id"],
        "self-delete",
        issued_seconds_ago=issued_seconds_ago,
    )

    if transport == "bearer":
        response = _delete_me(client, SELF_DELETE_BASE_PATH, bearer=token)
    else:
        csrf_token = issue_csrf_token(token)
        response = _delete_me(
            client,
            SELF_DELETE_BASE_PATH,
            cookies={
                "self-delete_access_token": token,
                "self-delete_csrf_token": csrf_token,
            },
            headers={"Origin": SELF_DELETE_ORIGIN, CSRF_HEADER_NAME: csrf_token},
        )

    assert response.status_code == expected_status
    if expected_status == 403:
        assert response.json()["detail"] == "REAUTHENTICATION_REQUIRED"
        assert response.headers.get_list("set-cookie") == []
        assert await async_db_test.get(User, user["user"]["id"]) is not None
    else:
        assert await async_db_test.get(User, user["user"]["id"]) is None


async def test_self_deletion_ignores_fresh_token_of_another_account(
    auth_client_factory,
    async_db_test,
    reset_user_deletion_hooks,
):
    client, owner = await make_self_delete_client(
        auth_client_factory,
        async_db_test,
        email="token-owner@example.com",
    )
    other = await create_user(
        client,
        async_db_test,
        email="token-other@example.com",
        tenant="self-delete",
    )
    stale_owner_token = await _mint_token(
        async_db_test,
        owner["user"]["id"],
        "self-delete",
        issued_seconds_ago=3600,
    )

    response = _delete_me(
        client,
        SELF_DELETE_BASE_PATH,
        bearer=stale_owner_token,
        cookies={"self-delete_access_token": other["access_token"]},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "REAUTHENTICATION_REQUIRED"
    assert await async_db_test.get(User, owner["user"]["id"]) is not None
    assert await async_db_test.get(User, other["user"]["id"]) is not None


async def test_admin_with_stale_token_still_gets_admin_self_delete_error(
    auth_client_factory,
    async_db_test,
    reset_user_deletion_hooks,
):
    client = make_auth_client(auth_client_factory, {"allow_self_deletion": True})
    admin = await create_user(
        client,
        async_db_test,
        email="stale-self-delete-admin@example.com",
        role="admin",
    )
    token = await _mint_token(
        async_db_test,
        admin["user"]["id"],
        "default",
        issued_seconds_ago=3600,
    )

    response = _delete_me(client, "/auth", bearer=token)

    assert response.status_code == 400
    assert response.json()["detail"] == "ADMIN_SELF_DELETE_NOT_ALLOWED"


async def test_signing_in_again_allows_self_deletion_after_reauthentication_error(
    auth_client_factory,
    async_db_test,
    reset_user_deletion_hooks,
):
    client = make_auth_client(auth_client_factory, {"allow_self_deletion": True})
    user = await create_user(client, async_db_test, email="reauthenticate@example.com")
    stale_token = await _mint_token(
        async_db_test,
        user["user"]["id"],
        "default",
        issued_seconds_ago=3600,
    )

    rejected = _delete_me(client, "/auth", bearer=stale_token)
    login_response = client.post(
        "/auth/login",
        data={"username": "reauthenticate@example.com", "password": "testpass123"},
    )
    deleted = _delete_me(client, "/auth", bearer=login_response.json()["access_token"])

    assert rejected.status_code == 403
    assert rejected.json()["detail"] == "REAUTHENTICATION_REQUIRED"
    assert deleted.status_code == 204
    assert await async_db_test.get(User, user["user"]["id"]) is None
