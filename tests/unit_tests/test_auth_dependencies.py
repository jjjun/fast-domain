"""Unit tests for authentication dependencies."""

import pytest
from fastapi import HTTPException, Request

from fast_domain.auth import is_tenant_member as exported_is_tenant_member
from fast_domain.auth.dependencies import (
    get_optional_user_any_mount,
    is_tenant_member,
    require_any_role,
    require_feature_enabled,
    require_tenant,
    require_tenant_role,
)
from fast_domain.auth.models import User, UserRole


def _user(role: str) -> User:
    return User(
        id=1,
        email="test@example.com",
        hashed_password="hashed",
        role=role,
        tenant="default",
        display_name="Test User",
    )


def _tenant_user(tenant: str, role: str = "user") -> User:
    return User(
        id=1,
        email="test@example.com",
        hashed_password="hashed",
        role=role,
        tenant=tenant,
        display_name="Test User",
    )


async def test_get_optional_user_any_mount_returns_none_without_token(async_db_test):
    request = Request({"type": "http", "method": "GET", "path": "/", "headers": []})

    result = await get_optional_user_any_mount(request, async_db_test)

    assert result is None


async def test_require_any_role_allows_listed_role():
    user = _user("visitor")

    result = await require_any_role("visitor")(user)

    assert result is user


async def test_require_any_role_denies_unlisted_role():
    dependency = require_any_role("visitor")

    with pytest.raises(HTTPException) as exc_info:
        await dependency(_user("user"))

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == (
        "Insufficient permissions. Required roles: visitor, admin"
    )


async def test_require_any_role_normalizes_surrounding_whitespace():
    user = _user(" visitor ")

    result = await require_any_role(" visitor ")(user)

    assert result is user


async def test_require_any_role_allows_admin_by_default():
    user = _user("admin")

    result = await require_any_role("visitor")(user)

    assert result is user


async def test_require_any_role_can_disable_implicit_admin_access():
    dependency = require_any_role("visitor", include_admin=False)

    with pytest.raises(HTTPException) as exc_info:
        await dependency(_user("admin"))

    assert exc_info.value.status_code == 403


async def test_require_any_role_allows_explicit_admin_in_strict_mode():
    user = _user("admin")

    result = await require_any_role(
        UserRole.ADMIN,
        include_admin=False,
    )(user)

    assert result is user


def test_require_any_role_rejects_empty_effective_allowlist():
    with pytest.raises(ValueError, match="At least one role is required"):
        require_any_role(include_admin=False)


async def test_require_tenant_allows_matching_tenant_user():
    dependency = require_tenant("a")
    user = _tenant_user("a")

    result = await dependency(user=user)

    assert result is user


async def test_require_tenant_rejects_foreign_tenant_user():
    """The tenant check is a redundant safety net independent of audience validation.

    Calling the returned dependency directly with an explicit `user=` bypasses
    the `Depends(...)` default (and therefore the audience-bound lookup), so
    this exercises only the tenant-equality check -- the same code path that
    stays load-bearing if two mounts are ever misconfigured with a shared
    audience.
    """
    dependency = require_tenant("b")
    foreign_user = _tenant_user("a")

    with pytest.raises(HTTPException) as exc_info:
        await dependency(user=foreign_user)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "TENANT_MISMATCH"


async def test_require_tenant_normalizes_tenant_name():
    dependency = require_tenant(" a ")
    user = _tenant_user("a")

    result = await dependency(user=user)

    assert result is user


def test_is_tenant_member_matches_require_tenant_normalization():
    user = _tenant_user(" a ")

    assert is_tenant_member(user, "a") is True
    assert is_tenant_member(user, "b") is False
    assert exported_is_tenant_member is is_tenant_member


async def test_require_feature_enabled_returns_404_when_disabled():
    dependency = require_feature_enabled(lambda: False)

    with pytest.raises(HTTPException) as exc_info:
        await dependency()

    assert exc_info.value.status_code == 404
    assert "feature" not in exc_info.value.detail.lower()


async def test_require_feature_enabled_passes_when_enabled():
    dependency = require_feature_enabled(lambda: True)

    assert await dependency() is None


async def test_require_feature_enabled_rechecks_callable_each_request():
    enabled = False
    calls = []

    def is_enabled():
        calls.append(enabled)
        return enabled

    dependency = require_feature_enabled(is_enabled)

    with pytest.raises(HTTPException):
        await dependency()

    enabled = True
    assert await dependency() is None
    assert calls == [False, True]


async def test_require_tenant_role_allows_listed_role():
    dependency = require_tenant_role("a", "editor")
    user = _tenant_user("a", role="editor")

    result = await dependency(user=user)

    assert result is user


async def test_require_tenant_role_denies_unlisted_role():
    dependency = require_tenant_role("a", "editor")
    user = _tenant_user("a", role="user")

    with pytest.raises(HTTPException) as exc_info:
        await dependency(user=user)

    assert exc_info.value.status_code == 403


async def test_require_tenant_role_does_not_allow_admin_by_default():
    dependency = require_tenant_role("a", "editor")
    user = _tenant_user("a", role="admin")

    with pytest.raises(HTTPException) as exc_info:
        await dependency(user=user)

    assert exc_info.value.status_code == 403


async def test_require_tenant_role_can_include_admin():
    dependency = require_tenant_role("a", "editor", include_admin=True)
    user = _tenant_user("a", role="admin")

    result = await dependency(user=user)

    assert result is user


def test_require_tenant_role_rejects_empty_effective_allowlist():
    with pytest.raises(ValueError, match="At least one role is required"):
        require_tenant_role("a", include_admin=False)
