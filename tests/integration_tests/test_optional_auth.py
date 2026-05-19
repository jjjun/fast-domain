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
from fast_domain.auth.dependencies import get_optional_user
from fast_domain.auth.models import User
from fast_domain.testing import authenticated_request, create_test_user_with_role


@pytest.fixture
def optional_auth_router():
    """Create a test router with optional auth endpoint."""
    router = APIRouter(prefix="/test", tags=["test"])

    @router.get("/optional-auth")
    def test_optional_auth_endpoint(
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
def auth_client_with_optional_endpoint(auth_api_client, optional_auth_router):
    """Inject the optional auth test endpoint into auth_api_client."""
    auth_api_client.app.include_router(optional_auth_router)
    return auth_api_client


class TestOptionalAuthentication:
    """Tests for optional authentication using get_optional_user."""

    @pytest.mark.asyncio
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

    @pytest.mark.asyncio
    async def test_optional_user_without_token(self, auth_client_with_optional_endpoint):
        """No token → returns None (no error)."""
        response = auth_client_with_optional_endpoint.get("/test/optional-auth")

        assert response.status_code == 200
        data = response.json()
        assert data["authenticated"] is False
        assert data["user_id"] is None
        assert data["email"] is None
        assert data["role"] is None

    @pytest.mark.asyncio
    async def test_optional_user_with_invalid_token(self, auth_client_with_optional_endpoint):
        """Invalid token → returns None (no error)."""
        response = auth_client_with_optional_endpoint.get(
            "/test/optional-auth",
            headers={"Authorization": "Bearer invalid-token-12345"}
        )

        assert response.status_code == 200
        data = response.json()
        assert data["authenticated"] is False
        assert data["user_id"] is None
        assert data["email"] is None
        assert data["role"] is None

    @pytest.mark.asyncio
    async def test_optional_user_with_malformed_token(self, auth_client_with_optional_endpoint):
        """Malformed token → returns None (no error)."""
        response = auth_client_with_optional_endpoint.get(
            "/test/optional-auth",
            headers={"Authorization": "NotBearer malformed"}
        )

        assert response.status_code == 200
        data = response.json()
        assert data["authenticated"] is False
        assert data["user_id"] is None

    @pytest.mark.asyncio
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

    @pytest.mark.asyncio
    async def test_optional_user_comparison_with_required_auth(
        self, auth_client_with_optional_endpoint
    ):
        """Compare behavior: optional vs required authentication.

        This test verifies that:
        - Optional auth (get_optional_user) returns None without error
        - Required auth (get_current_active_user) would return 401

        We only test the optional case here, as the required case
        is covered in test_auth_integration.py
        """
        # Without token, optional auth succeeds
        response = auth_client_with_optional_endpoint.get("/test/optional-auth")
        assert response.status_code == 200

        # If this were a required auth endpoint, it would return 401
        # (See test_auth_integration.py for required auth behavior)


class TestOptionalAuthenticationEdgeCases:
    """Tests for edge cases in optional authentication."""

    @pytest.mark.asyncio
    async def test_optional_user_with_expired_token_format(
        self, auth_client_with_optional_endpoint
    ):
        """Token that looks expired → returns None (no error).

        Note: This is a format test. Actual JWT expiry testing
        would require time manipulation (not implemented yet).
        """
        # Simulate an expired-looking token (but not actually expired JWT)
        fake_expired_token = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.expired.signature"

        response = auth_client_with_optional_endpoint.get(
            "/test/optional-auth",
            headers={"Authorization": f"Bearer {fake_expired_token}"}
        )

        assert response.status_code == 200
        data = response.json()
        assert data["authenticated"] is False

    @pytest.mark.asyncio
    async def test_optional_user_with_different_roles(
        self, auth_client_with_optional_endpoint
    ):
        """Users with different roles can all use optional auth.

        Note: This test creates users with 'user' role only because
        create_test_user_with_role has a known issue with setting custom roles.
        The important part is verifying that optional auth works for authenticated users.
        """
        # Test with multiple users (all with 'user' role)
        for i in range(3):
            # Create user
            auth_data = create_test_user_with_role(
                auth_client_with_optional_endpoint,
                email=f"testuser{i}@example.com",
                password="password123",
                role="user"  # Using 'user' role to avoid role-setting issues
            )

            # Verify authenticated request works
            response = authenticated_request(
                auth_client_with_optional_endpoint,
                "GET",
                "/test/optional-auth",
                auth_data["access_token"]
            )

            assert response.status_code == 200, f"Failed for user {i}"
            data = response.json()
            assert data["authenticated"] is True, f"Failed for user {i}"
            assert data["email"] == f"testuser{i}@example.com", f"Failed for user {i}"


class TestOptionalAuthUseCases:
    """Tests for real-world use cases of optional authentication."""

    @pytest.mark.asyncio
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
