"""Unit tests for authentication dependencies."""

import pytest
from fastapi import HTTPException

from fast_domain.auth.dependencies import require_any_role
from fast_domain.auth.models import User, UserRole


def _user(role: str) -> User:
    return User(
        id=1,
        email="test@example.com",
        hashed_password="hashed",
        role=role,
        display_name="Test User",
    )


@pytest.mark.asyncio
async def test_require_any_role_allows_listed_role():
    user = _user("visitor")

    result = await require_any_role("visitor")(user)

    assert result is user


@pytest.mark.asyncio
async def test_require_any_role_denies_unlisted_role():
    dependency = require_any_role("visitor")

    with pytest.raises(HTTPException) as exc_info:
        await dependency(_user("user"))

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == (
        "Insufficient permissions. Required roles: visitor, admin"
    )


@pytest.mark.asyncio
async def test_require_any_role_normalizes_surrounding_whitespace():
    user = _user(" visitor ")

    result = await require_any_role(" visitor ")(user)

    assert result is user


@pytest.mark.asyncio
async def test_require_any_role_allows_admin_by_default():
    user = _user("admin")

    result = await require_any_role("visitor")(user)

    assert result is user


@pytest.mark.asyncio
async def test_require_any_role_can_disable_implicit_admin_access():
    dependency = require_any_role("visitor", include_admin=False)

    with pytest.raises(HTTPException) as exc_info:
        await dependency(_user("admin"))

    assert exc_info.value.status_code == 403


@pytest.mark.asyncio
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
