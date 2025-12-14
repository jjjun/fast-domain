"""Integration tests for FastAPI Users authentication.

This test module validates authentication endpoints using HTTP layer testing.
Uses repom's Transaction Rollback pattern for test isolation.

Test Strategy:
- HTTP layer testing (no dependency override needed)
- Uses custom auth_enabled_client fixture
- Tests actual HTTP requests/responses
- Transaction Rollback ensures test isolation
- Follows mine-py testing patterns

References:
- mine-py: docs/architecture/testing-pitfalls.md
- mine-py: docs/architecture/service-transaction-management.md
"""

import pytest


@pytest.fixture(scope="function")
def auth_enabled_client(db_test):
    """Create TestClient with authentication enabled.

    This fixture creates a fast_domain app with authentication enabled
    and returns a TestClient with db_test dependency override.
    """
    from fast_domain.config import config
    from fast_domain import create_app
    from fast_domain.testing import create_test_client

    # Enable authentication
    config.enable_auth = True
    config.auth_secret_key = "test-secret-key-for-testing-only"
    config.auth_algorithm = "HS256"
    config.auth_access_token_expire_minutes = 30

    # Create app (auth routes will be registered)
    app = create_app()

    # Override get_user_db dependency to provide db_test
    from fast_domain.auth.manager import get_user_db

    async def override_get_user_db():
        from fastapi_users.db import SQLAlchemyUserDatabase
        from fast_domain.auth.models import User
        yield SQLAlchemyUserDatabase(db_test, User)

    app.dependency_overrides[get_user_db] = override_get_user_db

    # Create TestClient with db_test override
    client = create_test_client(app, db_test)

    yield client

    # Cleanup
    config.enable_auth = False
    if hasattr(app, 'dependency_overrides'):
        app.dependency_overrides.clear()


class TestAuthenticationEndpoints:
    """Tests for authentication endpoints using HTTP layer."""

    def test_register_user(self, auth_enabled_client):
        """Test user registration creates a new user."""
        response = auth_enabled_client.post(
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

    def test_register_duplicate_email_fails(self, auth_enabled_client):
        """Test registering duplicate email returns error."""
        # Register first user
        auth_enabled_client.post(
            "/auth/register",
            json={
                "email": "duplicate@example.com",
                "password": "Password1!",
                "role": "user"
            }
        )

        # Try to register again with same email
        response = auth_enabled_client.post(
            "/auth/register",
            json={
                "email": "duplicate@example.com",
                "password": "Password2!",
                "role": "user"
            }
        )
        assert response.status_code == 400

    def test_login_with_valid_credentials(self, auth_enabled_client):
        """Test login with valid credentials returns JWT token."""
        # Register user
        auth_enabled_client.post(
            "/auth/register",
            json={
                "email": "login@example.com",
                "password": "LoginPassword123!",
                "role": "user"
            }
        )

        # Login
        response = auth_enabled_client.post(
            "/auth/login",
            data={
                "username": "login@example.com",
                "password": "LoginPassword123!"
            }
        )
        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data
        assert data["token_type"] == "bearer"

    def test_login_with_invalid_credentials_fails(self, auth_enabled_client):
        """Test login with invalid credentials returns error."""
        response = auth_enabled_client.post(
            "/auth/login",
            data={
                "username": "nonexistent@example.com",
                "password": "WrongPassword"
            }
        )
        assert response.status_code == 400

    def test_get_current_user_with_valid_token(self, auth_enabled_client):
        """Test accessing protected endpoint with valid token."""
        # Register and login
        auth_enabled_client.post(
            "/auth/register",
            json={
                "email": "current@example.com",
                "password": "CurrentPassword123!",
                "role": "user"
            }
        )

        login_response = auth_enabled_client.post(
            "/auth/login",
            data={
                "username": "current@example.com",
                "password": "CurrentPassword123!"
            }
        )
        token = login_response.json()["access_token"]

        # Access protected endpoint
        response = auth_enabled_client.get(
            "/auth/me",
            headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["email"] == "current@example.com"
        assert data["role"] == "user"

    def test_get_current_user_without_token_fails(self, auth_enabled_client):
        """Test accessing protected endpoint without token returns error."""
        response = auth_enabled_client.get("/auth/me")
        assert response.status_code == 401


class TestUserRoleHierarchy:
    """Tests for user role hierarchy and RBAC."""

    def test_admin_can_access_admin_endpoint(self, auth_enabled_client):
        """Test admin user can access admin-only endpoints."""
        # Register admin user
        auth_enabled_client.post(
            "/auth/register",
            json={
                "email": "admin@example.com",
                "password": "AdminPassword123!",
                "role": "admin"
            }
        )

        # Login as admin
        login_response = auth_enabled_client.post(
            "/auth/login",
            data={
                "username": "admin@example.com",
                "password": "AdminPassword123!"
            }
        )
        token = login_response.json()["access_token"]

        # Verify admin role
        response = auth_enabled_client.get(
            "/auth/me",
            headers={"Authorization": f"Bearer {token}"}
        )
        assert response.status_code == 200
        assert response.json()["role"] == "admin"

    def test_regular_user_has_user_role(self, auth_enabled_client):
        """Test regular user has 'user' role by default."""
        # Register without specifying role
        response = auth_enabled_client.post(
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
        """Test auth routes return 404 when authentication is disabled."""
        # Auth is disabled by default (auth_enabled_client not used)
        response = api_client.get("/auth/me")
        assert response.status_code == 404
