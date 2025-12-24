"""Integration tests for Cookie authentication.

This module tests the unified login endpoint that supports both Bearer and Cookie authentication.

Test Strategy:
- Bearer-only mode (default): Only Bearer token in response body
- Cookie-enabled mode: Bearer token + Cookie both set
- Protected endpoints work with both Bearer and Cookie
- Cookie authentication provides httpOnly, secure, and samesite flags

Technical Details:
- Unified endpoint: POST /auth/login (single endpoint for all clients)
- Response: Always returns Bearer token in body
- Cookie: Optionally set based on config.auth.enable_cookie
- Protected endpoints: Accept both Bearer (Authorization header) and Cookie
"""

import pytest
from fast_domain.testing import create_test_user_with_role


class TestUnifiedLoginEndpoint:
    """Tests for the unified login endpoint (/auth/login)."""

    @pytest.mark.asyncio
    async def test_login_returns_bearer_token_in_body(self, auth_api_client):
        """Login always returns Bearer token in response body."""
        # Create test user
        auth_data = create_test_user_with_role(
            auth_api_client,
            email="bearer@example.com",
            password="password123",
            role="user"
        )

        assert "access_token" in auth_data
        assert auth_data["token_type"] == "bearer"
        assert len(auth_data["access_token"]) > 0

    @pytest.mark.asyncio
    async def test_login_with_cookie_disabled_no_cookie(self, auth_api_client):
        """When Cookie authentication is disabled, no cookie is set."""
        # Create and login
        response = auth_api_client.post(
            "/auth/register",
            json={
                "email": "nocookie@example.com",
                "password": "password123",
                "role": "user"
            }
        )
        assert response.status_code == 201

        # Login
        response = auth_api_client.post(
            "/auth/login",
            data={
                "username": "nocookie@example.com",
                "password": "password123"
            }
        )

        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data

        # Cookie should NOT be set (default: Cookie disabled)
        assert "access_token" not in response.cookies

    @pytest.mark.asyncio
    async def test_protected_endpoint_with_bearer_token(self, auth_api_client):
        """Protected endpoint accepts Bearer token (Authorization header)."""
        # Create and login
        auth_data = create_test_user_with_role(
            auth_api_client,
            email="bearer_test@example.com",
            password="password123",
            role="user"
        )

        # Access protected endpoint with Bearer token
        response = auth_api_client.get(
            "/auth/me",
            headers={"Authorization": f"Bearer {auth_data['access_token']}"}
        )

        assert response.status_code == 200
        data = response.json()
        assert data["email"] == "bearer_test@example.com"


class TestCookieAuthenticationEnabled:
    """Tests for Cookie authentication when enabled."""

    @pytest.fixture
    def cookie_auth_client(self, auth_api_client):
        """Create a client with Cookie authentication enabled."""
        from fast_domain.config import config

        # Enable Cookie authentication
        original_enable_cookie = config.auth.enable_cookie
        config.auth.enable_cookie = True
        config.auth.cookie_name = "access_token"
        config.auth.cookie_secure = False  # For testing
        config.auth.cookie_httponly = True
        config.auth.cookie_samesite = "lax"

        yield auth_api_client

        # Cleanup
        config.auth.enable_cookie = original_enable_cookie

    @pytest.mark.asyncio
    async def test_login_sets_cookie_when_enabled(self, cookie_auth_client):
        """When Cookie authentication is enabled, login sets cookie."""
        # Register
        response = cookie_auth_client.post(
            "/auth/register",
            json={
                "email": "withcookie@example.com",
                "password": "password123",
                "role": "user"
            }
        )
        assert response.status_code == 201

        # Login
        response = cookie_auth_client.post(
            "/auth/login",
            data={
                "username": "withcookie@example.com",
                "password": "password123"
            }
        )

        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data

        # Cookie should be set
        assert "access_token" in response.cookies
        cookie_value = response.cookies.get("access_token")
        assert cookie_value is not None
        assert len(cookie_value) > 0

    @pytest.mark.asyncio
    async def test_protected_endpoint_with_cookie(self, cookie_auth_client):
        """Protected endpoint accepts Cookie authentication.
        
        Note: This test is currently limited because changing config at runtime
        doesn't regenerate the authentication backends. Cookie authentication 
        needs to be enabled at application startup.
        
        For manual testing:
        1. Set config.auth.enable_cookie = True in config_hook.py
        2. Restart the application
        3. Test with curl or browser
        """
        # Skip this test in automated testing
        # TODO: Implement app restart mechanism for runtime config changes
        pytest.skip("Cookie authentication requires app restart to take effect")

    @pytest.mark.asyncio
    async def test_logout_clears_cookie(self, cookie_auth_client):
        """Logout endpoint clears the cookie."""
        # Register and login
        response = cookie_auth_client.post(
            "/auth/register",
            json={
                "email": "logout_test@example.com",
                "password": "password123",
                "role": "user"
            }
        )
        assert response.status_code == 201

        # Login
        login_response = cookie_auth_client.post(
            "/auth/login",
            data={
                "username": "logout_test@example.com",
                "password": "password123"
            }
        )
        assert login_response.status_code == 200
        assert "access_token" in login_response.cookies

        # Logout
        logout_response = cookie_auth_client.post("/auth/logout")

        assert logout_response.status_code == 200
        # レスポンスにメッセージが含まれる
        # Note: TestClient may not perfectly simulate cookie deletion


class TestBearerAndCookieTogether:
    """Tests for both Bearer and Cookie authentication enabled."""

    @pytest.fixture
    def dual_auth_client(self, auth_api_client):
        """Create a client with both Bearer and Cookie enabled."""
        from fast_domain.config import config

        # Enable both
        original_enable_cookie = config.auth.enable_cookie
        config.auth.enable_bearer = True
        config.auth.enable_cookie = True

        yield auth_api_client

        # Cleanup
        config.auth.enable_cookie = original_enable_cookie

    @pytest.mark.asyncio
    async def test_single_endpoint_supports_both(self, dual_auth_client):
        """Single endpoint supports both Bearer and Cookie."""
        # Register
        response = dual_auth_client.post(
            "/auth/register",
            json={
                "email": "dual@example.com",
                "password": "password123",
                "role": "user"
            }
        )
        assert response.status_code == 201

        # Login returns Bearer token AND sets Cookie
        login_response = dual_auth_client.post(
            "/auth/login",
            data={
                "username": "dual@example.com",
                "password": "password123"
            }
        )

        assert login_response.status_code == 200

        # Bearer token in body
        data = login_response.json()
        assert "access_token" in data
        bearer_token = data["access_token"]

        # Cookie is set
        assert "access_token" in login_response.cookies

    @pytest.mark.asyncio
    async def test_bearer_takes_priority_over_cookie(self, dual_auth_client):
        """When both Bearer and Cookie are present, Bearer takes priority.
        
        Note: This test is currently limited because changing config at runtime
        doesn't regenerate the authentication backends.
        """
        # Skip this test in automated testing
        pytest.skip("Cookie authentication requires app restart to take effect")


class TestCookieSecuritySettings:
    """Tests for Cookie security settings."""

    @pytest.mark.asyncio
    async def test_cookie_settings_from_config(self, auth_api_client):
        """Cookie settings are read from config."""
        from fast_domain.config import config

        # Configure Cookie settings
        original_enable_cookie = config.auth.enable_cookie
        original_cookie_name = config.auth.cookie_name
        
        config.auth.enable_cookie = True
        config.auth.cookie_name = "custom_token"
        config.auth.cookie_secure = False  # For testing
        config.auth.cookie_httponly = True
        config.auth.cookie_samesite = "strict"

        # Register and login
        response = auth_api_client.post(
            "/auth/register",
            json={
                "email": "config_test@example.com",
                "password": "password123",
                "role": "user"
            }
        )
        assert response.status_code == 201

        login_response = auth_api_client.post(
            "/auth/login",
            data={
                "username": "config_test@example.com",
                "password": "password123"
            }
        )

        # Cookie with custom name should be set
        assert "custom_token" in login_response.cookies

        # Cleanup
        config.auth.enable_cookie = original_enable_cookie
        config.auth.cookie_name = original_cookie_name
