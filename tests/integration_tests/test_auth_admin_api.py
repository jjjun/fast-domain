"""Integration tests for admin user management and its OpenAPI contract."""

import pytest

from fast_domain.testing import authenticated_request, create_test_user_with_role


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
                "tenant": "default",
                "bio": "Editor bio.",
                "is_active": False,
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["email"] == "editor-created@example.com"
        assert data["role"] == "editor"
        assert data["tenant"] == "default"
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
    async def test_admin_create_duplicate_email_race_is_reported_as_already_exists(
        self, auth_api_client, admin_user, monkeypatch
    ):
        from sqlalchemy.exc import IntegrityError

        from fast_domain.auth.manager import TenantScopedUserDatabase

        async def raise_integrity_error(self, create_dict):
            raise IntegrityError("INSERT INTO auth_users ...", {}, Exception("UNIQUE constraint failed"))

        monkeypatch.setattr(TenantScopedUserDatabase, "create", raise_integrity_error)
        admin_token = self._login_as_admin(auth_api_client, admin_user)

        response = authenticated_request(
            auth_api_client,
            "POST",
            "/auth/admin/users",
            admin_token,
            json={
                "email": "racing-admin-created@example.com",
                "password": "password123",
                "display_name": "Racing Created",
                "role": "editor",
                "tenant": "default",
            },
        )
        assert response.status_code == 400
        assert response.json()["detail"] == "USER_ALREADY_EXISTS"

    @pytest.mark.asyncio
    async def test_admin_create_non_unique_integrity_error_is_not_reported_as_already_exists(
        self, auth_api_client, admin_user, monkeypatch
    ):
        from sqlalchemy.exc import IntegrityError

        from fast_domain.auth.manager import TenantScopedUserDatabase

        async def raise_integrity_error(self, create_dict):
            raise IntegrityError(
                "INSERT INTO auth_users ...",
                {},
                Exception("NOT NULL constraint failed: auth_users.token_version"),
            )

        monkeypatch.setattr(TenantScopedUserDatabase, "create", raise_integrity_error)
        admin_token = self._login_as_admin(auth_api_client, admin_user)

        with pytest.raises(IntegrityError):
            authenticated_request(
                auth_api_client,
                "POST",
                "/auth/admin/users",
                admin_token,
                json={
                    "email": "not-null-admin-created@example.com",
                    "password": "password123",
                    "display_name": "Not Null Created",
                    "role": "editor",
                    "tenant": "default",
                },
            )

    @pytest.mark.asyncio
    async def test_admin_create_rejects_admin_role_outside_default_tenant(self, auth_api_client, admin_user):
        admin_token = self._login_as_admin(auth_api_client, admin_user)

        rejected = authenticated_request(
            auth_api_client,
            "POST",
            "/auth/admin/users",
            admin_token,
            json={
                "email": "acme-admin-created@example.com",
                "password": "password123",
                "display_name": "Acme Admin",
                "role": "admin",
                "tenant": "acme",
            },
        )
        assert rejected.status_code == 400
        assert rejected.json()["detail"] == "ADMIN_ROLE_REQUIRES_DEFAULT_TENANT"

        allowed = authenticated_request(
            auth_api_client,
            "POST",
            "/auth/admin/users",
            admin_token,
            json={
                "email": "default-admin-created@example.com",
                "password": "password123",
                "display_name": "Default Admin",
                "role": "admin",
                "tenant": "default",
            },
        )
        assert allowed.status_code == 201

    @pytest.mark.asyncio
    @pytest.mark.parametrize("role_suffix", ["\x00", "\u200b"])
    async def test_admin_create_rejects_admin_role_with_invisible_suffix_outside_default_tenant(
        self, auth_api_client, admin_user, role_suffix
    ):
        """Regression test for issue #388: a control or zero-width character appended
        to "admin" used to survive normalize_role() unchanged, so it read as a
        non-"admin" role string and slipped past the ADMIN_ROLE_REQUIRES_DEFAULT_TENANT
        gate while still ranking as admin everywhere ROLE_RANK is consulted."""
        admin_token = self._login_as_admin(auth_api_client, admin_user)

        response = authenticated_request(
            auth_api_client,
            "POST",
            "/auth/admin/users",
            admin_token,
            json={
                "email": "acme-invisible-admin@example.com",
                "password": "password123",
                "display_name": "Acme Admin",
                "role": f"admin{role_suffix}",
                "tenant": "acme",
            },
        )
        assert response.status_code == 400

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
    async def test_admin_list_users_rejects_nul_byte_tenant_filter(self, auth_api_client, admin_user):
        """Regression test for issue #388: normalize_tenant() rejecting a NUL byte
        must surface as 400, not an unhandled 500, since admin_list_users() calls it
        directly on the query param outside any try/except."""
        admin_token = self._login_as_admin(auth_api_client, admin_user)

        response = authenticated_request(
            auth_api_client,
            "GET",
            "/auth/admin/users",
            admin_token,
            params={"tenant": "acme\x00"},
        )
        assert response.status_code == 400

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
    @pytest.mark.parametrize(
        "payload",
        [
            {"display_name": None},
            {"role": None},
            {"is_active": None},
        ],
    )
    async def test_admin_update_rejects_null_for_non_nullable_fields(
        self, auth_api_client, admin_user, payload
    ):
        admin_token = self._login_as_admin(auth_api_client, admin_user)
        managed_user = create_test_user_with_role(
            auth_api_client,
            email="managed-null-update@example.com",
            role="user",
        )

        response = authenticated_request(
            auth_api_client,
            "PATCH",
            f"/auth/admin/users/{managed_user['user']['id']}",
            admin_token,
            json=payload,
        )

        assert response.status_code == 422

    @pytest.mark.asyncio
    async def test_admin_update_rejects_admin_role_outside_default_tenant(self, auth_api_client, admin_user):
        admin_token = self._login_as_admin(auth_api_client, admin_user)

        created = authenticated_request(
            auth_api_client,
            "POST",
            "/auth/admin/users",
            admin_token,
            json={
                "email": "acme-user-for-role-update@example.com",
                "password": "password123",
                "display_name": "Acme User",
                "role": "user",
                "tenant": "acme",
            },
        )
        assert created.status_code == 201
        user_id = created.json()["id"]

        response = authenticated_request(
            auth_api_client,
            "PATCH",
            f"/auth/admin/users/{user_id}",
            admin_token,
            json={"role": "admin"},
        )
        assert response.status_code == 400
        assert response.json()["detail"] == "ADMIN_ROLE_REQUIRES_DEFAULT_TENANT"

    @pytest.mark.asyncio
    async def test_admin_update_rejects_admin_role_with_nul_byte_outside_default_tenant(
        self, auth_api_client, admin_user
    ):
        """Regression test for issue #388, update path: a NUL-byte-suffixed "admin"
        role must not slip past the ADMIN_ROLE_REQUIRES_DEFAULT_TENANT gate the way
        test_admin_create_rejects_admin_role_with_invisible_suffix_outside_default_tenant
        covers for creation."""
        admin_token = self._login_as_admin(auth_api_client, admin_user)

        created = authenticated_request(
            auth_api_client,
            "POST",
            "/auth/admin/users",
            admin_token,
            json={
                "email": "acme-user-for-invisible-role-update@example.com",
                "password": "password123",
                "display_name": "Acme User",
                "role": "user",
                "tenant": "acme",
            },
        )
        assert created.status_code == 201
        user_id = created.json()["id"]

        response = authenticated_request(
            auth_api_client,
            "PATCH",
            f"/auth/admin/users/{user_id}",
            admin_token,
            json={"role": "admin\x00"},
        )
        assert response.status_code == 400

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

    @pytest.mark.asyncio
    async def test_admin_delete_user_revokes_previously_issued_token(self, auth_api_client, admin_user):
        """Regression test for issue #387: a JWT issued before a deletion must stop
        working immediately, not just prevent a fresh login with that account's
        password. Replaying the token was the gap the prior delete test missed."""
        admin_token = self._login_as_admin(auth_api_client, admin_user)
        victim = create_test_user_with_role(
            auth_api_client,
            email="victim@example.com",
            role="user",
        )
        victim_token = victim["access_token"]

        stale_check = authenticated_request(auth_api_client, "GET", "/auth/me", victim_token)
        assert stale_check.status_code == 200

        response = authenticated_request(
            auth_api_client,
            "DELETE",
            f"/auth/admin/users/{victim['user']['id']}",
            admin_token,
        )
        assert response.status_code == 204

        stale_response = authenticated_request(auth_api_client, "GET", "/auth/me", victim_token)
        assert stale_response.status_code == 401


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
