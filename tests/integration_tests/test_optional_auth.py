"""Integration tests for optional authentication (get_optional_user).

This module tests the get_optional_user dependency function,
which allows endpoints to accept both authenticated and unauthenticated requests.

Test Strategy:
- Uses auth_api_client fixture for testing
- Creates test endpoints that use get_optional_user
- Verifies 4 key scenarios:
  1. Valid token → returns User
  2. No token → returns None (no error)
  3. Invalid token → returns None (no error)
  4. Inactive user → returns None (no error)

Technical Details:
- get_optional_user uses fastapi_users.current_user(optional=True, active=True)
- Unlike get_current_active_user, it does NOT raise 401 on auth errors
- Returns None instead of raising HTTPException
- Test router is registered dynamically for each test
"""

from typing import Optional

import pytest
from fastapi import APIRouter, Depends

from fast_domain.auth.backend import get_jwt_strategy
from fast_domain.auth.dependencies import get_optional_user, require_any_role
from fast_domain.auth.models import User
from fast_domain.testing import authenticated_request, create_test_user_with_role


@pytest.fixture
def optional_auth_router():
    """Create a test router with optional auth endpoint."""
    router = APIRouter(prefix="/test", tags=["test"])

    @router.get("/optional-auth")
    def optional_auth_endpoint(
        current_user: Optional[User] = Depends(get_optional_user)
    ):
        """Test endpoint that uses optional authentication."""
        if current_user:
            return {
                "authenticated": True,
                "user_id": current_user.id,
                "email": current_user.email,
                "role": current_user.role if isinstance(current_user.role, str) else current_user.role.value,
            }
        else:
            return {
                "authenticated": False,
                "user_id": None,
                "email": None,
                "role": None,
            }

    return router


@pytest.fixture
def auth_client_with_optional_endpoint(private_auth_api_client, optional_auth_router):
    """Inject the optional auth test endpoint into auth_api_client."""
    private_auth_api_client.app.include_router(optional_auth_router)
    return private_auth_api_client


class TestOptionalAuthentication:
    """Tests for optional authentication using get_optional_user."""

    async def test_optional_user_with_valid_token(self, auth_client_with_optional_endpoint):
        """Valid token → returns User object."""
        # Create user and login
        auth_data = create_test_user_with_role(
            auth_client_with_optional_endpoint,
            email="optauth@example.com",
            password="password123",
            role="user"
        )

        # Make authenticated request
        response = authenticated_request(
            auth_client_with_optional_endpoint,
            "GET",
            "/test/optional-auth",
            auth_data["access_token"]
        )

        assert response.status_code == 200
        data = response.json()
        assert data["authenticated"] is True
        assert data["user_id"] is not None
        assert data["email"] == "optauth@example.com"
        assert data["role"] == "user"

    async def test_optional_user_without_token(self, auth_client_with_optional_endpoint):
        """No token → returns None (no error)."""
        response = auth_client_with_optional_endpoint.get("/test/optional-auth")

        assert response.status_code == 200
        data = response.json()
        assert data["authenticated"] is False
        assert data["user_id"] is None
        assert data["email"] is None
        assert data["role"] is None

    @pytest.mark.parametrize(
        "authorization",
        [
            pytest.param("Bearer invalid-token-12345", id="invalid-bearer-token"),
            pytest.param("NotBearer malformed", id="malformed-authorization"),
        ],
    )
    async def test_optional_user_with_invalid_or_malformed_token(
        self,
        auth_client_with_optional_endpoint,
        authorization,
    ):
        response = auth_client_with_optional_endpoint.get(
            "/test/optional-auth",
            headers={"Authorization": authorization},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["authenticated"] is False
        assert data["user_id"] is None
        assert data["email"] is None
        assert data["role"] is None

    async def test_optional_user_with_inactive_user_returns_none(
        self,
        auth_client_with_optional_endpoint,
        async_db_test,
    ):
        """Inactive user token → returns None (no error)."""
        inactive_user = User(
            email="inactive-optional@example.com",
            hashed_password="not-used",
            role="user",
            tenant="default",
            display_name="Inactive Optional",
            is_active=False,
            is_verified=True,
            is_superuser=False,
        )
        async_db_test.add(inactive_user)
        await async_db_test.commit()
        await async_db_test.refresh(inactive_user)

        token = await get_jwt_strategy().write_token(inactive_user)
        response = authenticated_request(
            auth_client_with_optional_endpoint,
            "GET",
            "/test/optional-auth",
            token,
        )

        assert response.status_code == 200
        data = response.json()
        assert data["authenticated"] is False
        assert data["user_id"] is None


class TestOptionalAuthenticationEdgeCases:
    """Tests for edge cases in optional authentication."""

    def test_optional_user_with_different_roles(
        self, auth_client_with_optional_endpoint
    ):
        """Users with different roles can all use optional auth."""
        for role in ("user", "admin", "editor"):
            # Create user
            auth_data = create_test_user_with_role(
                auth_client_with_optional_endpoint,
                email=f"testuser-{role}@example.com",
                password="password123",
                role=role,
            )

            # Verify authenticated request works
            response = authenticated_request(
                auth_client_with_optional_endpoint,
                "GET",
                "/test/optional-auth",
                auth_data["access_token"]
            )

            assert response.status_code == 200, f"Failed for role {role}"
            data = response.json()
            assert data["authenticated"] is True, f"Failed for role {role}"
            assert data["email"] == f"testuser-{role}@example.com", f"Failed for role {role}"
            assert data["role"] == role


class TestOptionalAuthUseCases:
    """Tests for real-world use cases of optional authentication."""

    async def test_public_items_with_personalization(
        self, auth_client_with_optional_endpoint
    ):
        """Simulate a public API that shows personalized data when logged in.

        Example: Product listing that shows favorites only for logged-in users.
        """
        # Add a test endpoint
        router = APIRouter(prefix="/test", tags=["test"])

        @router.get("/items")
        def list_items_with_optional_auth(
            current_user: Optional[User] = Depends(get_optional_user)
        ):
            items = ["item1", "item2", "item3"]

            if current_user:
                return {
                    "items": items,
                    "personalized": True,
                    "favorites": [f"fav_{current_user.id}_1"],  # Mock favorites
                }
            else:
                return {
                    "items": items,
                    "personalized": False,
                }

        auth_client_with_optional_endpoint.app.include_router(router)

        # Unauthenticated request
        response1 = auth_client_with_optional_endpoint.get("/test/items")
        assert response1.status_code == 200
        data1 = response1.json()
        assert data1["personalized"] is False
        assert "favorites" not in data1

        # Authenticated request
        auth_data = create_test_user_with_role(
            auth_client_with_optional_endpoint,
            email="shopper@example.com",
            password="password123",
            role="user"
        )
        response2 = authenticated_request(
            auth_client_with_optional_endpoint,
            "GET",
            "/test/items",
            auth_data["access_token"]
        )
        assert response2.status_code == 200
        data2 = response2.json()
        assert data2["personalized"] is True
        assert "favorites" in data2
        assert len(data2["favorites"]) > 0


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
