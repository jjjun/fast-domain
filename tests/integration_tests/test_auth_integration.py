"""Integration tests for FastAPI Users authentication."""

import pytest

from fast_domain.testing import authenticated_request, create_test_user_with_role


class TestAuthenticationEndpoints:
    @pytest.mark.asyncio
    async def test_register_user(self, auth_api_client, test_user):
        response = auth_api_client.post(
            "/auth/register",
            json={
                "email": "newuser@example.com",
                "password": "SecurePassword123!",
                "display_name": "New User",
                "bio": "New user bio.",
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["email"] == "newuser@example.com"
        assert data["role"] == "user"
        assert data["display_name"] == "New User"
        assert data["bio"] == "New user bio."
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
            },
        )
        assert response.status_code == 400

    @pytest.mark.asyncio
    async def test_register_ignores_admin_role_input(self, auth_api_client):
        response = auth_api_client.post(
            "/auth/register",
            json={
                "email": "role-escalation@example.com",
                "password": "SecurePassword123!",
                "display_name": "Escalation User",
                "role": "admin",
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["role"] == "user"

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
        assert "bio" in data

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
        assert "bio" in data
        assert data["display_name"] == test_user.display_name
        assert "is_superuser" not in data
        assert "is_verified" not in data

    @pytest.mark.asyncio
    async def test_profile_endpoint_updates_display_name_avatar_and_bio(self, auth_api_client, test_user):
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
                "bio": "Updated user bio.",
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert data["display_name"] == "Updated User"
        assert data["avatar_url"] == "https://example.com/updated.png"
        assert data["bio"] == "Updated user bio."

        me_response = authenticated_request(auth_api_client, "GET", "/auth/me", token)
        assert me_response.status_code == 200
        me_data = me_response.json()
        assert me_data["display_name"] == "Updated User"
        assert me_data["avatar_url"] == "https://example.com/updated.png"
        assert me_data["bio"] == "Updated user bio."

    @pytest.mark.asyncio
    async def test_profile_endpoint_trims_blank_bio_to_null(self, auth_api_client, test_user):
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
            json={"bio": "   "},
        )

        assert response.status_code == 200
        assert response.json()["bio"] is None


class TestAdminUserManagement:
    @staticmethod
    def _login_as_admin(auth_api_client, admin_user) -> str:
        login_response = auth_api_client.post(
            "/auth/login",
            data={
                "username": admin_user.email,
                "password": "adminpass123",
            },
        )
        assert login_response.status_code == 200
        return login_response.json()["access_token"]

    @pytest.mark.asyncio
    async def test_admin_create_user_requires_admin(self, auth_api_client):
        regular_user = create_test_user_with_role(
            auth_api_client,
            email="regular-admin-create@example.com",
            role="user",
        )
        auth_api_client.cookies.clear()

        unauthenticated = auth_api_client.post(
            "/auth/admin/users",
            json={
                "email": "new-admin-created@example.com",
                "password": "password123",
                "display_name": "Created User",
                "role": "editor",
            },
        )
        assert unauthenticated.status_code == 401

        forbidden = authenticated_request(
            auth_api_client,
            "POST",
            "/auth/admin/users",
            regular_user["access_token"],
            json={
                "email": "new-admin-created@example.com",
                "password": "password123",
                "display_name": "Created User",
                "role": "editor",
            },
        )
        assert forbidden.status_code == 403

    @pytest.mark.asyncio
    async def test_admin_can_create_user_with_role(self, auth_api_client, admin_user):
        admin_token = self._login_as_admin(auth_api_client, admin_user)

        response = authenticated_request(
            auth_api_client,
            "POST",
            "/auth/admin/users",
            admin_token,
            json={
                "email": "editor-created@example.com",
                "password": "password123",
                "display_name": "Editor Created",
                "role": "editor",
                "bio": "Editor bio.",
                "is_active": False,
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["email"] == "editor-created@example.com"
        assert data["role"] == "editor"
        assert data["bio"] == "Editor bio."

        login_response = auth_api_client.post(
            "/auth/login",
            data={
                "username": "editor-created@example.com",
                "password": "password123",
            },
        )
        assert login_response.status_code == 400

    @pytest.mark.asyncio
    async def test_admin_create_rejects_superuser_or_verified_fields(self, auth_api_client, admin_user):
        admin_token = self._login_as_admin(auth_api_client, admin_user)

        response = authenticated_request(
            auth_api_client,
            "POST",
            "/auth/admin/users",
            admin_token,
            json={
                "email": "invalid-admin-flags@example.com",
                "password": "password123",
                "display_name": "Invalid Flags",
                "role": "editor",
                "is_superuser": True,
                "is_verified": True,
            },
        )
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_admin_list_users_requires_admin(self, auth_api_client, admin_user):
        create_test_user_with_role(
            auth_api_client,
            email="list-regular@example.com",
            role="user",
        )
        admin_token = self._login_as_admin(auth_api_client, admin_user)
        regular_user = create_test_user_with_role(
            auth_api_client,
            email="list-user@example.com",
            role="user",
        )
        auth_api_client.cookies.clear()

        unauthenticated = auth_api_client.get("/auth/admin/users")
        assert unauthenticated.status_code == 401

        forbidden = authenticated_request(
            auth_api_client,
            "GET",
            "/auth/admin/users",
            regular_user["access_token"],
        )
        assert forbidden.status_code == 403

        allowed = authenticated_request(
            auth_api_client,
            "GET",
            "/auth/admin/users",
            admin_token,
        )
        assert allowed.status_code == 200
        emails = {item["email"] for item in allowed.json()}
        assert admin_user.email in emails
        assert "list-user@example.com" in emails

    @pytest.mark.asyncio
    async def test_admin_can_update_user_role_fields(self, auth_api_client, admin_user):
        admin_token = self._login_as_admin(auth_api_client, admin_user)
        managed_user = create_test_user_with_role(
            auth_api_client,
            email="managed-user@example.com",
            role="user",
        )

        response = authenticated_request(
            auth_api_client,
            "PATCH",
            f"/auth/admin/users/{managed_user['user']['id']}",
            admin_token,
            json={
                "display_name": "Managed Editor",
                "role": "support",
                "is_active": False,
                "avatar_url": "https://example.com/support.png",
                "bio": "Managed support bio.",
            },
        )
        assert response.status_code == 200
        data = response.json()
        assert data["display_name"] == "Managed Editor"
        assert data["role"] == "support"
        assert data["bio"] == "Managed support bio."

        login_response = auth_api_client.post(
            "/auth/login",
            data={
                "username": "managed-user@example.com",
                "password": "testpass123",
            },
        )
        assert login_response.status_code == 400

    @pytest.mark.asyncio
    async def test_admin_update_rejects_superuser_or_verified_fields(self, auth_api_client, admin_user):
        admin_token = self._login_as_admin(auth_api_client, admin_user)
        managed_user = create_test_user_with_role(
            auth_api_client,
            email="managed-user-invalid-update@example.com",
            role="user",
        )

        response = authenticated_request(
            auth_api_client,
            "PATCH",
            f"/auth/admin/users/{managed_user['user']['id']}",
            admin_token,
            json={
                "is_superuser": True,
                "is_verified": True,
            },
        )
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_admin_delete_user_forbids_self_delete(self, auth_api_client, admin_user):
        admin_token = self._login_as_admin(auth_api_client, admin_user)

        response = authenticated_request(
            auth_api_client,
            "DELETE",
            f"/auth/admin/users/{admin_user.id}",
            admin_token,
        )
        assert response.status_code == 400

    @pytest.mark.asyncio
    async def test_admin_can_delete_other_user(self, auth_api_client, admin_user):
        admin_token = self._login_as_admin(auth_api_client, admin_user)
        managed_user = create_test_user_with_role(
            auth_api_client,
            email="delete-me@example.com",
            role="user",
        )

        response = authenticated_request(
            auth_api_client,
            "DELETE",
            f"/auth/admin/users/{managed_user['user']['id']}",
            admin_token,
        )
        assert response.status_code == 204

        login_response = auth_api_client.post(
            "/auth/login",
            data={
                "username": "delete-me@example.com",
                "password": "testpass123",
            },
        )
        assert login_response.status_code == 400


class TestAuthOpenAPIContract:
    def test_admin_create_schema_does_not_expose_superuser_or_verified(self, auth_api_client):
        response = auth_api_client.get("/openapi.json")
        assert response.status_code == 200

        schema = response.json()
        admin_create = schema["components"]["schemas"]["AdminUserCreate"]
        properties = admin_create["properties"]

        assert "is_superuser" not in properties
        assert "is_verified" not in properties

    def test_admin_update_schema_does_not_expose_superuser_or_verified(self, auth_api_client):
        response = auth_api_client.get("/openapi.json")
        assert response.status_code == 200

        schema = response.json()
        admin_update = schema["components"]["schemas"]["AdminUserUpdate"]
        properties = admin_update["properties"]

        assert "is_superuser" not in properties
        assert "is_verified" not in properties

    def test_me_schema_does_not_expose_superuser_or_verified(self, auth_api_client):
        response = auth_api_client.get("/openapi.json")
        assert response.status_code == 200

        schema = response.json()
        me_schema = schema["components"]["schemas"]["MeResponse"]
        properties = me_schema["properties"]

        assert "is_superuser" not in properties
        assert "is_verified" not in properties
