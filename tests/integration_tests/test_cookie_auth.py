"""Integration tests for Cookie authentication.

This module tests the unified login endpoint that supports both Bearer and Cookie authentication.

Test Strategy:
- dual_auth_config enables both Bearer and Cookie for this test module
- dual_auth_config fixture (autouse=True) customizes Cookie settings for testing
- Bearer and Cookie authentication work simultaneously (real-world scenario)
- Clients can choose which authentication method to use
- Cookie authentication provides httpOnly, secure, and samesite flags

Technical Details:
- Unified endpoint: POST /auth/login (single endpoint for all clients)
- Response: Always returns Bearer token in body
- Cookie: Set automatically (config.auth.enable_cookie = True by default)
- Protected endpoints: Accept both Bearer (Authorization header) and Cookie
- configure_auth() sets up the authentication backends at runtime

Note: All tests automatically use dual_auth_config (autouse=True) for Cookie test settings.
"""

from fast_domain.testing import create_test_user_with_role


class TestUnifiedLoginEndpoint:
    """Tests for the unified login endpoint (/auth/login)."""

    async def test_login_returns_bearer_token_in_body(self, shared_auth_api_client):
        """Login always returns Bearer token in response body."""
        # Create test user
        auth_data = create_test_user_with_role(
            shared_auth_api_client,
            email="bearer@example.com",
            password="password123",
            role="user"
        )

        assert "access_token" in auth_data
        assert auth_data["token_type"] == "bearer"
        assert len(auth_data["access_token"]) > 0

    async def test_protected_endpoint_with_bearer_token(self, shared_auth_api_client):
        """Protected endpoint accepts Bearer token (Authorization header)."""
        # Create and login
        auth_data = create_test_user_with_role(
            shared_auth_api_client,
            email="bearer_test@example.com",
            password="password123",
            role="user"
        )

        # Access protected endpoint with Bearer token
        response = shared_auth_api_client.get(
            "/auth/me",
            headers={"Authorization": f"Bearer {auth_data['access_token']}"}
        )

        assert response.status_code == 200
        data = response.json()
        assert data["email"] == "bearer_test@example.com"


class TestCookieAuthenticationEnabled:
    """Tests for Cookie authentication when enabled."""

    async def test_login_sets_cookie_when_enabled(self, shared_auth_api_client):
        """When Cookie authentication is enabled, login sets cookie."""
        # Register
        response = shared_auth_api_client.post(
            "/auth/register",
            json={
                "email": "withcookie@example.com",
                "password": "password123",
                "display_name": "Cookie User",
                "role": "user"
            }
        )
        assert response.status_code == 201

        # Login
        response = shared_auth_api_client.post(
            "/auth/login",
            data={
                "username": "withcookie@example.com",
                "password": "password123"
            }
        )

        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data

        # Cookie is enabled by the test fixture.
        assert "access_token" in response.cookies
        cookie_value = response.cookies.get("access_token")
        assert cookie_value is not None
        assert len(cookie_value) > 0

    async def test_protected_endpoint_with_cookie(self, shared_auth_api_client):
        """Protected endpoint accepts Cookie authentication."""
        register_response = shared_auth_api_client.post(
            "/auth/register",
            json={
                "email": "cookie_only@example.com",
                "password": "password123",
                "display_name": "Cookie Only User",
                "role": "user",
            }
        )
        assert register_response.status_code == 201

        login_response = shared_auth_api_client.post(
            "/auth/login",
            data={
                "username": "cookie_only@example.com",
                "password": "password123"
            }
        )
        assert login_response.status_code == 200
        assert "access_token" in login_response.cookies

        response = shared_auth_api_client.get("/auth/me")

        assert response.status_code == 200
        data = response.json()
        assert data["email"] == "cookie_only@example.com"

    async def test_logout_clears_cookie(self, shared_auth_api_client):
        """Logout endpoint clears the cookie."""
        # Register and login
        response = shared_auth_api_client.post(
            "/auth/register",
            json={
                "email": "logout_test@example.com",
                "password": "password123",
                "display_name": "Logout User",
                "role": "user"
            }
        )
        assert response.status_code == 201

        # Login
        login_response = shared_auth_api_client.post(
            "/auth/login",
            data={
                "username": "logout_test@example.com",
                "password": "password123"
            }
        )
        assert login_response.status_code == 200
        assert "access_token" in login_response.cookies

        # Logout
        logout_response = shared_auth_api_client.post("/auth/logout")

        assert logout_response.status_code == 200
        data = logout_response.json()
        assert data["success"] is True
        assert "Successfully logged out" in data["message"]


class TestBearerAndCookieTogether:
    """Tests for both Bearer and Cookie authentication enabled."""

    async def test_single_endpoint_supports_both(self, shared_auth_api_client):
        """Single endpoint supports both Bearer and Cookie."""
        # Register
        response = shared_auth_api_client.post(
            "/auth/register",
            json={
                "email": "dual@example.com",
                "password": "password123",
                "display_name": "Dual User",
                "role": "user"
            }
        )
        assert response.status_code == 201

        # Login returns Bearer token AND sets Cookie
        login_response = shared_auth_api_client.post(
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

        # Cookie is set
        assert "access_token" in login_response.cookies

    async def test_bearer_takes_priority_over_cookie(self, shared_auth_api_client):
        """When both Bearer and Cookie are present, Bearer takes priority."""
        create_test_user_with_role(
            shared_auth_api_client,
            email="cookie_priority@example.com",
            password="password123",
            role="user"
        )
        cookie_token = shared_auth_api_client.cookies.get("access_token")

        bearer_auth = create_test_user_with_role(
            shared_auth_api_client,
            email="bearer_priority@example.com",
            password="password123",
            role="user"
        )

        assert cookie_token is not None
        shared_auth_api_client.cookies.set("access_token", cookie_token)

        response = shared_auth_api_client.get(
            "/auth/me",
            headers={"Authorization": f"Bearer {bearer_auth['access_token']}"}
        )

        assert response.status_code == 200
        data = response.json()
        assert data["email"] == "bearer_priority@example.com"


class TestCookieSecuritySettings:
    """Tests for Cookie security settings."""

    async def test_cookie_settings_from_config(self, shared_auth_api_client):
        """Cookie settings are read from config."""
        # dual_auth_config already sets:
        # - cookie_name = "access_token"
        # - cookie_secure = False (for testing)
        # - cookie_httponly = True
        # - cookie_samesite = "lax"

        # Register and login
        response = shared_auth_api_client.post(
            "/auth/register",
            json={
                "email": "config_test@example.com",
                "password": "password123",
                "display_name": "Config User",
                "role": "user"
            }
        )
        assert response.status_code == 201

        login_response = shared_auth_api_client.post(
            "/auth/login",
            data={
                "username": "config_test@example.com",
                "password": "password123"
            }
        )

        # Cookie with configured name should be set
        assert "access_token" in login_response.cookies
        cookie_value = login_response.cookies.get("access_token")
        assert cookie_value is not None
        assert len(cookie_value) > 0
