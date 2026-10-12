"""Unit and database integration tests for auth capabilities."""

import pytest
from fastapi import HTTPException, Request

from fast_domain.auth.capabilities import (
    get_capability,
    list_capabilities,
    normalize_capability_name,
    set_capability,
)
from fast_domain.auth.dependencies import require_capability
from fast_domain.auth.models import User


def _request() -> Request:
    return Request({"type": "http", "method": "GET", "path": "/", "headers": []})


@pytest.mark.parametrize("name", ["sync_access", "feature-2", "a" * 64])
def test_normalize_capability_name_accepts_valid_slugs(name):
    assert normalize_capability_name(name) == name


@pytest.mark.parametrize("name", ["", "Sync", "has space", "ümlaut", "a" * 65, "a.b"])
def test_normalize_capability_name_rejects_invalid_slugs(name):
    with pytest.raises(ValueError):
        normalize_capability_name(name)


async def test_capability_service_and_dependency(async_db_test):
    user = User(
        email="capability-user@example.com",
        hashed_password="hashed",
        role="user",
        tenant="capability-test",
        display_name="Capability User",
    )
    async_db_test.add(user)
    await async_db_test.flush()

    dependency = require_capability("capability-test", "sync_access")
    request = _request()
    assert await get_capability(async_db_test, user.id, "sync_access") is False
    with pytest.raises(HTTPException) as exc_info:
        await dependency(request=request, user=user, session=async_db_test)
    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "CAPABILITY_REQUIRED"

    await set_capability(async_db_test, user.id, "sync_access", True)
    assert await get_capability(async_db_test, user.id, "sync_access") is True
    assert await dependency(request=_request(), user=user, session=async_db_test) is user

    capabilities = await list_capabilities(async_db_test, user.id)
    assert len(capabilities) == 1
    assert capabilities[0].name == "sync_access"
    assert capabilities[0].value is True


def test_require_capability_validates_name_when_built():
    with pytest.raises(ValueError):
        require_capability("tenant", "Invalid Name")
