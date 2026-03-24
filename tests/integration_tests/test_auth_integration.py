"""Integration tests for FastAPI Users authentication."""

import pytest

from fast_domain.testing import authenticated_request


class TestAuthenticationEndpoints:
    @pytest.mark.asyncio
    async def test_register_user(self, auth_api_client, test_user):
        response = auth_api_client.post(
            "/auth/register",
            json={
                "email": "newuser@example.com",
                "password": "SecurePassword123!",
                "display_name": "New User",
                "role": "user",
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["email"] == "newuser@example.com"
        assert data["role"] == "user"
        assert data["display_name"] == "New User"
        assert "id" in data
        assert test_user.email == "test@test.com"

    @pytest.mark.asyncio
    async def test_register_requires_display_name(self, auth_api_client):
        response = auth_api_client.post(
            "/auth/register",
            json={
                "email": "missing-name@example.com",
                "password": "SecurePassword123!",
            },
        )
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_register_duplicate_email_fails(self, auth_api_client, test_user):
        response = auth_api_client.post(
            "/auth/register",
            json={
                "email": test_user.email,
                "password": "Password2!",
                "display_name": "Duplicate User",
                "role": "user",
            },
        )
        assert response.status_code == 400

    @pytest.mark.asyncio
    async def test_login_with_valid_credentials(self, auth_api_client, test_user):
        response = auth_api_client.post(
            "/auth/login",
            data={
                "username": test_user.email,
                "password": "testpass123",
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data
        assert data["token_type"] == "bearer"

    @pytest.mark.asyncio
    async def test_login_with_invalid_credentials_fails(self, auth_api_client):
        response = auth_api_client.post(
            "/auth/login",
            data={
                "username": "nonexistent@example.com",
                "password": "WrongPassword",
            },
        )
        assert response.status_code == 400

    @pytest.mark.asyncio
    async def test_get_current_user_with_valid_token(self, auth_api_client, test_user):
        login_response = auth_api_client.post(
            "/auth/login",
            data={
                "username": test_user.email,
                "password": "testpass123",
            },
        )
        token = login_response.json()["access_token"]

        response = authenticated_request(auth_api_client, "GET", "/auth/me", token)
        assert response.status_code == 200
        data = response.json()
        assert data["email"] == test_user.email
        assert data["display_name"] == test_user.display_name

    @pytest.mark.asyncio
    async def test_get_current_user_without_token_fails(self, auth_api_client):
        response = auth_api_client.get("/auth/me")
        assert response.status_code == 401


class TestUserRoleHierarchy:
    @pytest.mark.asyncio
    async def test_admin_can_access_admin_endpoint(self, auth_api_client, admin_user):
        login_response = auth_api_client.post(
            "/auth/login",
            data={
                "username": admin_user.email,
                "password": "adminpass123",
            },
        )
        token = login_response.json()["access_token"]

        response = authenticated_request(auth_api_client, "GET", "/auth/me", token)
        assert response.status_code == 200
        assert response.json()["role"] == "admin"

    @pytest.mark.asyncio
    async def test_regular_user_has_user_role(self, auth_api_client):
        response = auth_api_client.post(
            "/auth/register",
            json={
                "email": "regular@example.com",
                "password": "RegularPassword123!",
                "display_name": "Regular User",
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["role"] == "user"
        assert data["display_name"] == "Regular User"


class TestAuthDisabled:
    def test_auth_routes_not_available_when_disabled(self, api_client):
        response = api_client.get("/auth/me")
        assert response.status_code == 401


class TestExplicitSchemas:
    @pytest.mark.asyncio
    async def test_login_returns_token_response_schema(self, auth_api_client, test_user):
        response = auth_api_client.post(
            "/auth/login",
            data={
                "username": test_user.email,
                "password": "testpass123",
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data
        assert data["token_type"] == "bearer"

    @pytest.mark.asyncio
    async def test_logout_returns_logout_response_schema(self, auth_api_client, test_user):
        login_response = auth_api_client.post(
            "/auth/login",
            data={
                "username": test_user.email,
                "password": "testpass123",
            },
        )
        token = login_response.json()["access_token"]

        response = authenticated_request(auth_api_client, "POST", "/auth/logout", token)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["message"] == "Successfully logged out"

    @pytest.mark.asyncio
    async def test_me_returns_me_response_schema(self, auth_api_client, test_user):
        login_response = auth_api_client.post(
            "/auth/login",
            data={
                "username": test_user.email,
                "password": "testpass123",
            },
        )
        token = login_response.json()["access_token"]

        response = authenticated_request(auth_api_client, "GET", "/auth/me", token)
        assert response.status_code == 200
        data = response.json()
        assert "display_name" in data
        assert "avatar_url" in data
        assert data["display_name"] == test_user.display_name

    @pytest.mark.asyncio
    async def test_profile_endpoint_updates_display_name_and_avatar(self, auth_api_client, test_user):
        login_response = auth_api_client.post(
            "/auth/login",
            data={
                "username": test_user.email,
                "password": "testpass123",
            },
        )
        token = login_response.json()["access_token"]

        response = authenticated_request(
            auth_api_client,
            "PATCH",
            "/auth/profile",
            token,
            json={
                "display_name": "Updated User",
                "avatar_url": "https://example.com/updated.png",
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert data["display_name"] == "Updated User"
        assert data["avatar_url"] == "https://example.com/updated.png"

        me_response = authenticated_request(auth_api_client, "GET", "/auth/me", token)
        assert me_response.status_code == 200
        me_data = me_response.json()
        assert me_data["display_name"] == "Updated User"
        assert me_data["avatar_url"] == "https://example.com/updated.png"
