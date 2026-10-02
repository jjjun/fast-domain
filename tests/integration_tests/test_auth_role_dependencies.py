"""Integration tests for role allowlist authentication dependencies."""

import pytest
from fastapi import APIRouter, Depends

from fast_domain.auth.backend import get_jwt_strategy
from fast_domain.auth.dependencies import require_any_role
from fast_domain.auth.models import User
from fast_domain.testing import authenticated_request


@pytest.mark.asyncio
async def test_require_any_role_rejects_inactive_allowed_user(
    private_auth_api_client,
    async_db_test,
):
    router = APIRouter()

    @router.get("/test/visitor")
    async def visitor_endpoint(
        user: User = Depends(require_any_role("visitor")),
    ):
        return {"user_id": user.id}

    private_auth_api_client.app.include_router(router)
    inactive_user = User(
        email="inactive-visitor@example.com",
        hashed_password="not-used",
        role="visitor",
        tenant="default",
        display_name="Inactive Visitor",
        is_active=False,
        is_verified=True,
        is_superuser=False,
    )
    async_db_test.add(inactive_user)
    await async_db_test.commit()
    await async_db_test.refresh(inactive_user)
    token = await get_jwt_strategy().write_token(inactive_user)

    response = authenticated_request(
        private_auth_api_client,
        "GET",
        "/test/visitor",
        token,
    )

    assert response.status_code == 401
