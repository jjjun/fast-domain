"""Integration tests for tenant isolation of the admin user management API."""

import pytest

from fast_domain.testing import authenticated_request, create_test_user_with_role


class TestTenantIsolation:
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
    async def test_admin_create_without_tenant_returns_422(self, auth_api_client, admin_user):
        admin_token = self._login_as_admin(auth_api_client, admin_user)

        response = authenticated_request(
            auth_api_client,
            "POST",
            "/auth/admin/users",
            admin_token,
            json={
                "email": "no-tenant@example.com",
                "password": "password123",
                "display_name": "No Tenant",
                "role": "editor",
            },
        )
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_admin_create_with_explicit_tenant_isolates_duplicate_email(
        self,
        auth_api_client,
        admin_user,
        test_user,
    ):
        admin_token = self._login_as_admin(auth_api_client, admin_user)

        response = authenticated_request(
            auth_api_client,
            "POST",
            "/auth/admin/users",
            admin_token,
            json={
                "email": test_user.email,
                "password": "other-tenant-password",
                "display_name": "Other Tenant Twin",
                "role": "user",
                "tenant": "acme",
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["tenant"] == "acme"
        assert data["email"] == test_user.email

        duplicate = authenticated_request(
            auth_api_client,
            "POST",
            "/auth/admin/users",
            admin_token,
            json={
                "email": test_user.email,
                "password": "another-password",
                "display_name": "Duplicate Twin",
                "role": "user",
                "tenant": "acme",
            },
        )
        assert duplicate.status_code == 400

        default_mount_login = auth_api_client.post(
            "/auth/login",
            data={
                "username": test_user.email,
                "password": "other-tenant-password",
            },
        )
        assert default_mount_login.status_code == 400

        default_mount_original_login = auth_api_client.post(
            "/auth/login",
            data={
                "username": test_user.email,
                "password": "testpass123",
            },
        )
        assert default_mount_original_login.status_code == 200

    @pytest.mark.asyncio
    async def test_admin_update_rejects_tenant_field(self, auth_api_client, admin_user):
        admin_token = self._login_as_admin(auth_api_client, admin_user)
        managed_user = create_test_user_with_role(
            auth_api_client,
            email="tenant-update-target@example.com",
            role="user",
        )

        response = authenticated_request(
            auth_api_client,
            "PATCH",
            f"/auth/admin/users/{managed_user['user']['id']}",
            admin_token,
            json={"tenant": "acme"},
        )
        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_admin_list_users_filters_by_tenant(self, auth_api_client, admin_user):
        admin_token = self._login_as_admin(auth_api_client, admin_user)

        created = authenticated_request(
            auth_api_client,
            "POST",
            "/auth/admin/users",
            admin_token,
            json={
                "email": "acme-listed@example.com",
                "password": "password123",
                "display_name": "Acme User",
                "role": "user",
                "tenant": "acme",
            },
        )
        assert created.status_code == 201

        filtered = authenticated_request(
            auth_api_client,
            "GET",
            "/auth/admin/users?tenant=acme",
            admin_token,
        )
        assert filtered.status_code == 200
        emails = {item["email"] for item in filtered.json()}
        assert emails == {"acme-listed@example.com"}

        default_only = authenticated_request(
            auth_api_client,
            "GET",
            "/auth/admin/users?tenant=default",
            admin_token,
        )
        assert default_only.status_code == 200
        default_emails = {item["email"] for item in default_only.json()}
        assert "acme-listed@example.com" not in default_emails
        assert admin_user.email in default_emails

        every_tenant = authenticated_request(
            auth_api_client,
            "GET",
            "/auth/admin/users",
            admin_token,
        )
        assert every_tenant.status_code == 200
        every_emails = {item["email"] for item in every_tenant.json()}
        assert "acme-listed@example.com" in every_emails
        assert admin_user.email in every_emails

    @pytest.mark.asyncio
    async def test_me_response_includes_tenant(self, auth_api_client, test_user):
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
        assert response.json()["tenant"] == "default"

    def test_create_test_user_with_role_direct_inserts_into_explicit_tenant(
        self,
        auth_api_client,
    ):
        created = create_test_user_with_role(
            auth_api_client,
            email="explicit-tenant-helper@example.com",
            role="user",
            tenant="acme",
        )
        assert created["user"]["tenant"] == "acme"
        assert created["access_token"] is None
