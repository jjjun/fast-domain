"""Integration tests for per-tenant auth mounts (audience, cookies, CSRF, streaming)."""

from __future__ import annotations

import pytest
from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from fast_domain.auth.config import GoogleSignupProfile, TenantMount
from fast_domain.auth.dependencies import (
    get_optional_user_any_mount,
    require_admin,
    require_tenant,
)
from fast_domain.auth.google import GoogleIdentity
from fast_domain.auth.models import OAuthAccount, User
from fast_domain.auth.streaming import resolve_stream_auth_user
from fast_domain.testing import (
    authenticated_request,
    create_test_user_with_role,
    default_google_profile,
)


def _two_mount_app() -> FastAPI:
    from fast_domain.auth.api.routes import create_auth_router

    app = FastAPI()
    app.include_router(create_auth_router())

    router = APIRouter()

    @router.get("/protected/a")
    async def protected_a(user: User = Depends(require_tenant("a"))):
        return {"user_id": user.id, "tenant": user.tenant}

    @router.get("/protected/b")
    async def protected_b(user: User = Depends(require_tenant("b"))):
        return {"user_id": user.id, "tenant": user.tenant}

    @router.get("/protected/admin")
    async def protected_admin(user: User = Depends(require_admin)):
        return {"user_id": user.id}

    @router.get("/protected/any-mount")
    async def protected_any_mount(
        user: User | None = Depends(get_optional_user_any_mount),
    ):
        return {"email": user.email if user else None}

    @router.get("/stream/a")
    async def stream_a(request: Request):
        user = await resolve_stream_auth_user(request, tenant="a")

        async def body():
            yield f"data: {user.email}\n\n"

        return StreamingResponse(body(), media_type="text/event-stream")

    app.include_router(router)
    return app


def _two_tenant_mounts() -> list[TenantMount]:
    return [
        TenantMount(
            tenant="a",
            base_path="/a/auth",
            allow_user_registration=True,
            allow_user_registration_in_production=True,
        ),
        TenantMount(
            tenant="b",
            base_path="/b/auth",
            allow_user_registration=True,
            allow_user_registration_in_production=True,
        ),
    ]


def _two_mount_client(auth_client_factory, test_config):
    test_config.auth.enable = True
    test_config.auth.allow_user_registration = True
    test_config.auth.allow_user_registration_in_production = True
    test_config.auth.tenant_mounts = _two_tenant_mounts()

    app = _two_mount_app()
    return auth_client_factory(app, tenant_mounts=test_config.auth.tenant_mounts)


def test_login_is_isolated_per_tenant_mount(auth_client_factory, test_config):
    client = _two_mount_client(auth_client_factory, test_config)
    email = "shared@example.com"
    password = "SamePassword123"

    default_auth = create_test_user_with_role(client, email=email, password=password)
    a_auth = create_test_user_with_role(client, email=email, password=password, tenant="a")
    b_auth = create_test_user_with_role(client, email=email, password=password, tenant="b")

    default_me = authenticated_request(client, "GET", "/auth/me", default_auth["access_token"])
    a_me = authenticated_request(client, "GET", "/a/auth/me", a_auth["access_token"])
    b_me = authenticated_request(client, "GET", "/b/auth/me", b_auth["access_token"])

    assert default_me.status_code == 200
    assert default_me.json()["tenant"] == "default"
    assert a_me.status_code == 200
    assert a_me.json()["tenant"] == "a"
    assert b_me.status_code == 200
    assert b_me.json()["tenant"] == "b"
    assert len({default_me.json()["id"], a_me.json()["id"], b_me.json()["id"]}) == 3


def test_token_from_mount_a_is_rejected_by_other_mounts(auth_client_factory, test_config):
    client = _two_mount_client(auth_client_factory, test_config)
    a_auth = create_test_user_with_role(client, email="a-user@example.com", tenant="a")

    wrong_tenant = authenticated_request(client, "GET", "/protected/b", a_auth["access_token"])
    assert wrong_tenant.status_code == 401

    right_tenant = authenticated_request(client, "GET", "/protected/a", a_auth["access_token"])
    assert right_tenant.status_code == 200

    admin_route = authenticated_request(client, "GET", "/protected/admin", a_auth["access_token"])
    assert admin_route.status_code == 401


def test_default_tenant_admin_token_is_rejected_by_require_tenant(auth_client_factory, test_config):
    client = _two_mount_client(auth_client_factory, test_config)
    admin_auth = create_test_user_with_role(client, email="admin@example.com", role="admin")

    tenant_route = authenticated_request(client, "GET", "/protected/a", admin_auth["access_token"])
    assert tenant_route.status_code == 401

    admin_route = authenticated_request(client, "GET", "/protected/admin", admin_auth["access_token"])
    assert admin_route.status_code == 200


def test_login_sets_per_mount_cookies_that_coexist_and_logout_is_scoped(
    auth_client_factory, test_config
):
    client = _two_mount_client(auth_client_factory, test_config)

    create_test_user_with_role(client, email="cookie-default@example.com")
    create_test_user_with_role(client, email="cookie-a@example.com", tenant="a")

    assert client.cookies.get("access_token") is not None
    assert client.cookies.get("a_access_token") is not None

    logout_a = client.post("/a/auth/logout")
    assert logout_a.status_code == 200
    assert client.cookies.get("a_access_token") is None
    assert client.cookies.get("access_token") is not None


def test_admin_api_is_not_routable_under_any_tenant_mount(auth_client_factory, test_config):
    client = _two_mount_client(auth_client_factory, test_config)
    a_auth = create_test_user_with_role(client, email="not-admin@example.com", tenant="a")

    for base_path in ("/a/auth", "/b/auth"):
        response = authenticated_request(
            client, "GET", f"{base_path}/admin/users", a_auth["access_token"]
        )
        assert response.status_code == 404


def test_resolve_stream_auth_user_rejects_default_tenant_token_for_other_mount(
    auth_client_factory, test_config
):
    client = _two_mount_client(auth_client_factory, test_config)
    default_auth = create_test_user_with_role(client, email="stream-default@example.com")
    a_auth = create_test_user_with_role(client, email="stream-a@example.com", tenant="a")
    client.cookies.clear()

    rejected = authenticated_request(client, "GET", "/stream/a", default_auth["access_token"])
    assert rejected.status_code == 401

    allowed = authenticated_request(client, "GET", "/stream/a", a_auth["access_token"])
    assert allowed.status_code == 200


def test_resolve_stream_auth_user_falls_back_to_cookie_when_bearer_is_invalid(
    auth_client_factory, test_config
):
    client = _two_mount_client(auth_client_factory, test_config)
    a_auth = create_test_user_with_role(
        client,
        email="stream-cookie-fallback@example.com",
        tenant="a",
    )
    client.cookies.set("a_access_token", a_auth["access_token"])

    response = client.get(
        "/stream/a",
        headers={"Authorization": "Bearer invalid-token"},
    )

    assert response.status_code == 200
    assert "stream-cookie-fallback@example.com" in response.text


def test_optional_user_any_mount_falls_back_to_cookie_when_bearer_is_invalid(
    auth_client_factory, test_config
):
    client = _two_mount_client(auth_client_factory, test_config)
    a_auth = create_test_user_with_role(
        client,
        email="media-cookie-fallback@example.com",
        tenant="a",
    )
    client.cookies.set("a_access_token", a_auth["access_token"])

    response = client.get(
        "/protected/any-mount",
        headers={"Authorization": "Bearer invalid-token"},
    )

    assert response.status_code == 200
    assert response.json() == {"email": "media-cookie-fallback@example.com"}


def _csrf_client_for_tenant_a(
    auth_client_factory,
    test_config,
    monkeypatch,
    extra_router=None,
    enable_default_registration=False,
):
    from fast_domain import configure_middleware
    from fast_domain.auth.api.routes import create_auth_router

    test_config.auth.enable = True
    if enable_default_registration:
        test_config.auth.allow_user_registration = True
        test_config.auth.allow_user_registration_in_production = True
    test_config.auth.tenant_mounts = [
        TenantMount(
            tenant="a",
            base_path="/a/auth",
            allow_user_registration=True,
            allow_user_registration_in_production=True,
        ),
    ]
    monkeypatch.setattr(test_config.auth, "csrf_trusted_origins", ["https://app.example.test"])

    app = FastAPI()
    configure_middleware(app)
    app.include_router(create_auth_router())
    if extra_router is not None:
        app.include_router(extra_router)

    return auth_client_factory(app, tenant_mounts=test_config.auth.tenant_mounts)


def test_csrf_on_mount_own_path_validates_against_its_own_cookie_names(
    auth_client_factory, test_config, monkeypatch
):
    from fast_domain.auth.csrf import CSRF_HEADER_NAME

    client = _csrf_client_for_tenant_a(auth_client_factory, test_config, monkeypatch)
    auth_data = create_test_user_with_role(client, email="csrf-a-own@example.com", tenant="a")

    missing_token = client.post("/a/auth/logout", headers={"Origin": "https://app.example.test"})
    assert missing_token.status_code == 403

    ok = client.post(
        "/a/auth/logout",
        headers={"Origin": "https://app.example.test", CSRF_HEADER_NAME: auth_data["csrf_token"]},
    )
    assert ok.status_code == 200


def test_csrf_on_application_route_uses_carried_mount_cookie_names(
    auth_client_factory, test_config, monkeypatch
):
    from fast_domain.auth.csrf import CSRF_HEADER_NAME

    router = APIRouter()

    @router.post("/mutate-a")
    async def mutate_a(_: User = Depends(require_tenant("a"))):
        return {"ok": True}

    client = _csrf_client_for_tenant_a(
        auth_client_factory, test_config, monkeypatch, extra_router=router
    )
    auth_data = create_test_user_with_role(client, email="csrf-a-app@example.com", tenant="a")

    missing_token = client.post("/mutate-a", headers={"Origin": "https://app.example.test"})
    assert missing_token.status_code == 403

    ok = client.post(
        "/mutate-a",
        headers={"Origin": "https://app.example.test", CSRF_HEADER_NAME: auth_data["csrf_token"]},
    )
    assert ok.status_code == 200


def test_csrf_middleware_resolves_mounts_from_registry_not_config(
    auth_client_factory, test_config, monkeypatch
):
    """CookieCSRFMiddleware must use the backend mount registry (#369), not
    ``config.auth.resolve_mount_for_path`` / ``resolve_all_mounts``, which
    rebuild a ``ResolvedAuthMount`` per mount on every request."""
    from fast_domain.auth.config import AuthConfig
    from fast_domain.auth.csrf import CSRF_HEADER_NAME

    client = _csrf_client_for_tenant_a(auth_client_factory, test_config, monkeypatch)
    auth_data = create_test_user_with_role(client, email="csrf-a-registry@example.com", tenant="a")

    def _fail(*_args, **_kwargs):
        raise AssertionError(
            "CookieCSRFMiddleware must resolve mounts from the backend registry"
        )

    monkeypatch.setattr(AuthConfig, "resolve_mount_for_path", _fail)
    monkeypatch.setattr(AuthConfig, "resolve_all_mounts", _fail)

    ok = client.post(
        "/a/auth/logout",
        headers={"Origin": "https://app.example.test", CSRF_HEADER_NAME: auth_data["csrf_token"]},
    )
    assert ok.status_code == 200


def test_csrf_on_application_route_matches_correct_session_with_multiple_mounts_logged_in(
    auth_client_factory, test_config, monkeypatch
):
    """A dual-session browser (default mount plus tenant a's mount both
    logged in) must still be able to act on tenant a's route with tenant a's
    own CSRF token, even though the default mount is scanned first (#382)."""
    from fast_domain.auth.csrf import CSRF_HEADER_NAME, issue_csrf_token

    router = APIRouter()

    @router.post("/mutate-a")
    async def mutate_a(_: User = Depends(require_tenant("a"))):
        return {"ok": True}

    client = _csrf_client_for_tenant_a(
        auth_client_factory, test_config, monkeypatch, extra_router=router
    )
    a_auth = create_test_user_with_role(client, email="csrf-multi-a@example.com", tenant="a")

    # Simulate a dual-session browser that also carries a default-mount
    # session cookie pair (the default mount is scanned first in mount
    # registry order); the CSRF middleware never verifies the cookie's JWT,
    # so a self-consistent (cookie, csrf_cookie) pair is enough to reproduce
    # the default mount being present alongside tenant a's own session.
    default_cookie_value = "default-mount-session-token"
    client.cookies.set("access_token", default_cookie_value)
    client.cookies.set("csrf_token", issue_csrf_token(default_cookie_value))

    assert client.cookies.get("access_token") is not None
    assert client.cookies.get("a_access_token") is not None

    ok = client.post(
        "/mutate-a",
        headers={"Origin": "https://app.example.test", CSRF_HEADER_NAME: a_auth["csrf_token"]},
    )
    assert ok.status_code == 200


def test_csrf_on_mount_own_path_falls_back_to_scan_when_own_cookie_missing(
    auth_client_factory, test_config, monkeypatch
):
    """When the path resolves to mount a but a's own cookie is absent, CSRF
    must still be enforced via the scan fallback rather than skipped
    entirely (#382)."""
    client = _csrf_client_for_tenant_a(
        auth_client_factory,
        test_config,
        monkeypatch,
        enable_default_registration=True,
    )
    create_test_user_with_role(client, email="csrf-fallback-default@example.com")

    assert client.cookies.get("access_token") is not None
    assert client.cookies.get("a_access_token") is None

    missing_origin = client.post("/a/auth/logout")
    assert missing_origin.status_code == 403


def test_csrf_on_mount_own_path_pins_to_resolved_mount_ignoring_other_mounts_token(
    auth_client_factory, test_config, monkeypatch
):
    """When the path resolves to mount a and a's own cookie is present, the
    scan short-circuits to that single candidate (middleware.py's
    ``if cookie_token is not None: candidates = [(mount, cookie_token)]``).
    A different, currently-logged-in mount's otherwise-valid CSRF token must
    not satisfy that short circuit, even though it would satisfy the scan
    fallback used when no mount owns the path (#382)."""
    from fast_domain.auth.csrf import CSRF_HEADER_NAME, issue_csrf_token

    client = _csrf_client_for_tenant_a(auth_client_factory, test_config, monkeypatch)
    a_auth = create_test_user_with_role(client, email="csrf-pin-a@example.com", tenant="a")

    # Simulate a dual-session browser that also carries a valid default-mount
    # session cookie pair, as in
    # test_csrf_on_application_route_matches_correct_session_with_multiple_mounts_logged_in.
    default_cookie_value = "default-mount-session-token"
    default_csrf_token = issue_csrf_token(default_cookie_value)
    client.cookies.set("access_token", default_cookie_value)
    client.cookies.set("csrf_token", default_csrf_token)

    assert client.cookies.get("access_token") is not None
    assert client.cookies.get("a_access_token") is not None

    wrong_mount_token = client.post(
        "/a/auth/logout",
        headers={"Origin": "https://app.example.test", CSRF_HEADER_NAME: default_csrf_token},
    )
    assert wrong_mount_token.status_code == 403

    ok = client.post(
        "/a/auth/logout",
        headers={"Origin": "https://app.example.test", CSRF_HEADER_NAME: a_auth["csrf_token"]},
    )
    assert ok.status_code == 200


@pytest.mark.asyncio
async def test_google_signup_profile_provisions_and_links_per_tenant(
    auth_client_factory, test_config, async_db_test, monkeypatch
):
    async def verify(*_args, **_kwargs):
        return GoogleIdentity(
            subject="shared-google-subject",
            email="shared-google@example.com",
            email_verified=True,
            hd=None,
            name="Shared User",
            picture=None,
        )

    monkeypatch.setattr("fast_domain.auth.api.routes.google.verify_google_id_token", verify)

    from fast_domain.auth.api.routes import create_auth_router

    test_config.auth.enable = True
    test_config.auth.google_client_id = "global-client-id"
    test_config.auth.tenant_mounts = [TenantMount(tenant="a", base_path="/a/auth")]
    test_config.auth.google_signup_profiles = [
        default_google_profile(allow_signup=True),
        GoogleSignupProfile(
            path="/a/auth/google",
            allow_signup=True,
            tenant="a",
        ),
    ]

    app = FastAPI()
    app.include_router(create_auth_router())
    client = auth_client_factory(
        app,
        auth_config={"enable_cookie": False},
        tenant_mounts=test_config.auth.tenant_mounts,
    )

    default_response = client.post("/auth/google/id-token", json={"id_token": "credential"})
    assert default_response.status_code == 200

    tenant_a_response = client.post("/a/auth/google", json={"id_token": "credential"})
    assert tenant_a_response.status_code == 200

    users = (
        await async_db_test.scalars(
            select(User).where(User.email == "shared-google@example.com")
        )
    ).all()
    assert {user.tenant for user in users} == {"default", "a"}
    assert len(users) == 2

    links = (
        await async_db_test.scalars(
            select(OAuthAccount).where(OAuthAccount.subject == "shared-google-subject")
        )
    ).all()
    assert len(links) == 2
    assert {link.tenant for link in links} == {"default", "a"}
