"""Integration tests for FastAPI Users authentication.

This test module validates authentication endpoints using fast_domain's
integrated auth testing utilities.

Test Strategy:
- Uses auth_api_client fixture from fast_domain.testing
- Helper functions (create_test_user_with_role, authenticated_request) simplify tests
- repom's async Transaction Rollback pattern ensures test isolation
- No manual setup required - fixtures handle everything

Technical Details:
- auth_api_client automatically enables authentication and provides TestClient
- FastAPI Users v13.0.0 requires async SQLAlchemy Session (handled by fixture)
- Each test runs in isolated async transaction
- All auth configuration is managed by testing.py

Endpoint Path Testing:
- These tests use the default auth endpoint path (/auth)
- Custom base_path configurations (e.g., /api/v1/auth) are NOT tested
- FastAPI Users' router generation happens at import time, making it difficult
  to test different path configurations without complex mocking
- If you customize config.auth.base_path:
  * Config properties (login_endpoint, etc.) will return correct paths
  * However, actual endpoint behavior with custom paths is not guaranteed by tests
  * Manual testing is recommended after changing base_path
- See: tests/unit_tests/test_config.py for config property tests
"""

import pytest
from fast_domain.testing import (
    create_test_user_with_role,
    authenticated_request,
    get_auth_headers,
)


class TestAuthenticationEndpoints:
    """Tests for authentication endpoints using integrated auth client."""

    @pytest.mark.asyncio
    async def test_register_user(self, auth_api_client, test_user):
        """Test user registration creates a new user.

        Note: test_user fixture is loaded for demonstration,
        but this test creates a new user via API.
        """
        response = auth_api_client.post(
            "/auth/register",
            json={
                "email": "newuser@example.com",
                "password": "SecurePassword123!",
                "role": "user"
            }
        )
        assert response.status_code == 201
        data = response.json()
        assert data["email"] == "newuser@example.com"
        assert data["role"] == "user"
        assert "id" in data

        # Verify test_user fixture also exists (but with different email)
        assert test_user.email == "test@test.com"

    @pytest.mark.asyncio
    async def test_register_duplicate_email_fails(self, auth_api_client, test_user):
        """Test registering duplicate email returns error."""
        # Try to register with same email as test_user
        response = auth_api_client.post(
            "/auth/register",
            json={
                "email": test_user.email,  # "test@test.com"
                "password": "Password2!",
                "role": "user"
            }
        )
        assert response.status_code == 400

    @pytest.mark.asyncio
    async def test_login_with_valid_credentials(self, auth_api_client, test_user):
        """Test login with valid credentials returns JWT token."""
        # Login with test_user
        response = auth_api_client.post(
            "/auth/login",
            data={
                "username": test_user.email,  # "test@test.com"
                "password": "testpass123"
            }
        )
        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data
        assert data["token_type"] == "bearer"

    @pytest.mark.asyncio
    async def test_login_with_invalid_credentials_fails(self, auth_api_client):
        """Test login with invalid credentials returns error."""
        response = auth_api_client.post(
            "/auth/login",
            data={
                "username": "nonexistent@example.com",
                "password": "WrongPassword"
            }
        )
        assert response.status_code == 400

    @pytest.mark.asyncio
    async def test_get_current_user_with_valid_token(self, auth_api_client, test_user):
        """Test accessing protected endpoint with valid token.

        Uses helper functions for cleaner test code.
        """
        # Login with test_user
        login_response = auth_api_client.post(
            "/auth/login",
            data={
                "username": test_user.email,
                "password": "testpass123"
            }
        )
        token = login_response.json()["access_token"]

        # Access protected endpoint using helper
        response = authenticated_request(
            auth_api_client,
            "GET",
            "/auth/me",
            token
        )
        assert response.status_code == 200
        data = response.json()
        assert data["email"] == test_user.email

    @pytest.mark.asyncio
    async def test_get_current_user_without_token_fails(self, auth_api_client):
        """Test accessing protected endpoint without token returns error."""
        response = auth_api_client.get("/auth/me")
        assert response.status_code == 401


class TestUserRoleHierarchy:
    """Tests for user role hierarchy and RBAC."""

    @pytest.mark.asyncio
    async def test_admin_can_access_admin_endpoint(self, auth_api_client, admin_user):
        """Test admin user can access admin-only endpoints."""
        # Login as admin_user
        login_response = auth_api_client.post(
            "/auth/login",
            data={
                "username": admin_user.email,
                "password": "adminpass123"
            }
        )
        token = login_response.json()["access_token"]

        # Verify admin role using helper
        response = authenticated_request(
            auth_api_client,
            "GET",
            "/auth/me",
            token
        )
        assert response.status_code == 200
        assert response.json()["role"] == "admin"

    @pytest.mark.asyncio
    async def test_regular_user_has_user_role(self, auth_api_client):
        """Test regular user has 'user' role by default."""
        # Register without specifying role
        response = auth_api_client.post(
            "/auth/register",
            json={
                "email": "regular@example.com",
                "password": "RegularPassword123!"
            }
        )
        assert response.status_code == 201
        data = response.json()
        assert data["role"] == "user"  # Default role


class TestAuthDisabled:
    """Tests for when authentication is disabled."""

    def test_auth_routes_not_available_when_disabled(self, api_client):
        """Test auth routes return 401 when authentication is disabled.

        Note: When config.auth.enable = False, auth routes are still loaded
        but authentication is disabled. This results in 401 Unauthorized
        (not 404) because the endpoint exists but requires authentication.
        """
        # Auth is disabled by default (auth_api_client not used)
        response = api_client.get("/auth/me")
        # Auth routes exist but authentication is disabled → 401
        assert response.status_code == 401


class TestExplicitSchemas:
    """Tests for explicit authentication schemas (LoginRequest, TokenResponse, etc.)."""

    @pytest.mark.asyncio
    async def test_login_returns_token_response_schema(self, auth_api_client, test_user):
        """Test login endpoint returns TokenResponse schema."""
        response = auth_api_client.post(
            "/auth/login",
            data={
                "username": test_user.email,
                "password": "testpass123",
            }
        )
        assert response.status_code == 200

        # TokenResponse スキーマを検証
        data = response.json()
        assert "access_token" in data
        assert "token_type" in data
        assert data["token_type"] == "bearer"
        assert isinstance(data["access_token"], str)
        assert len(data["access_token"]) > 0

    @pytest.mark.asyncio
    async def test_logout_returns_logout_response_schema(self, auth_api_client, test_user):
        """Test logout endpoint returns LogoutResponse schema."""
        # まずログイン
        login_response = auth_api_client.post(
            "/auth/login",
            data={
                "username": test_user.email,
                "password": "testpass123",
            }
        )
        token = login_response.json()["access_token"]

        # ログアウト
        response = authenticated_request(
            auth_api_client,
            "POST",
            "/auth/logout",
            token,
        )

        # 統一ログアウトエンドポイントは 200 OK + LogoutResponse を返す
        assert response.status_code == 200
        
        # LogoutResponse スキーマを確認
        data = response.json()
        assert "success" in data
        assert data["success"] is True
        assert "message" in data
        assert data["message"] == "Successfully logged out"

    @pytest.mark.asyncio
    async def test_me_returns_me_response_schema(self, auth_api_client, test_user):
        """Test /auth/me endpoint returns MeResponse schema."""
        # まずログイン
        login_response = auth_api_client.post(
            "/auth/login",
            data={
                "username": test_user.email,
                "password": "testpass123",
            }
        )
        token = login_response.json()["access_token"]

        # 現在のユーザー情報を取得
        response = authenticated_request(
            auth_api_client,
            "GET",
            "/auth/me",
            token,
        )
        assert response.status_code == 200

        # MeResponse スキーマを検証
        data = response.json()
        assert "id" in data
        assert "email" in data
        assert "role" in data
        assert "is_active" in data
        assert "is_superuser" in data
        assert "is_verified" in data

        # データ型を検証
        assert isinstance(data["id"], int)
        assert isinstance(data["email"], str)
        assert isinstance(data["role"], str)
        assert isinstance(data["is_active"], bool)
        assert isinstance(data["is_superuser"], bool)
        assert isinstance(data["is_verified"], bool)

        # 実際の値を検証
        assert data["email"] == test_user.email
        assert data["role"] == test_user.role

    @pytest.mark.asyncio
    async def test_login_with_invalid_credentials_returns_error_response(self, auth_api_client):
        """Test login with invalid credentials returns ErrorResponse schema."""
        response = auth_api_client.post(
            "/auth/login",
            data={
                "username": "nonexistent@example.com",
                "password": "WrongPassword123!",
            }
        )

        # FastAPI Users は無効な認証情報に対して 400 Bad Request を返す
        assert response.status_code == 400
        data = response.json()
        assert "detail" in data
        assert isinstance(data["detail"], str)
        assert len(data["detail"]) > 0

    @pytest.mark.asyncio
    async def test_me_without_token_returns_error_response(self, auth_api_client):
        """Test /auth/me without token returns ErrorResponse schema."""
        response = auth_api_client.get("/auth/me")

        # ErrorResponse スキーマを検証（401 Unauthorized）
        assert response.status_code == 401
        data = response.json()
        assert "detail" in data
        assert isinstance(data["detail"], str)
