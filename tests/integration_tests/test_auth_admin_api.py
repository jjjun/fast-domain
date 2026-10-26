"""Integration tests for admin user management and its OpenAPI contract."""

import pytest

from fast_domain.testing import authenticated_request, create_test_user_with_role
from tests.support.auth import raise_integrity_error


class TestAdminUserManagement:
    async def test_admin_capability_routes_filter_and_idempotence(
        self, shared_auth_api_client, admin_user, admin_token, async_db_test
    ):
        from sqlalchemy import select

        from fast_domain.auth.models import UserCapability

        missing = authenticated_request(
            shared_auth_api_client,
            "PUT",
            "/auth/admin/users/-1/capabilities/sync_access",
            admin_token,
            json={"value": True},
        )
        assert missing.status_code == 404
        assert missing.json()["detail"] == "USER_NOT_FOUND"

        created = authenticated_request(
            shared_auth_api_client,
            "POST",
            "/auth/admin/users",
            admin_token,
            json={
                "email": "capability-target@example.com",
                "password": "password123",
                "display_name": "Capability Target",
                "role": "user",
                "tenant": "acme",
            },
        )
        assert created.status_code == 201
        user_id = created.json()["id"]

        mismatch = authenticated_request(
            shared_auth_api_client,
            "PUT",
            f"/auth/admin/users/{user_id}/capabilities/sync_access?tenant=default",
            admin_token,
            json={"value": True},
        )
        assert mismatch.status_code == 409
        assert mismatch.json()["detail"] == "CAPABILITY_TENANT_MISMATCH"

        invalid_name = authenticated_request(
            shared_auth_api_client,
            "PUT",
            f"/auth/admin/users/{user_id}/capabilities/Invalid",
            admin_token,
            json={"value": True},
        )
        assert invalid_name.status_code == 400
        assert invalid_name.json()["detail"] == "INVALID_CAPABILITY_NAME"

        path = f"/auth/admin/users/{user_id}/capabilities/sync_access?tenant=acme"
        first_set = authenticated_request(
            shared_auth_api_client,
            "PUT",
            path,
            admin_token,
            json={"value": True},
        )
        second_set = authenticated_request(
            shared_auth_api_client,
            "PUT",
            path,
            admin_token,
            json={"value": True},
        )
        assert first_set.status_code == 200
        assert first_set.json() == {"name": "sync_access", "value": True}
        assert second_set.status_code == 200
        rows = (
            await async_db_test.execute(
                select(UserCapability).where(UserCapability.user_id == user_id)
            )
        ).scalars().all()
        assert len(rows) == 1

        mismatched_delete = authenticated_request(
            shared_auth_api_client,
            "DELETE",
            f"/auth/admin/users/{user_id}/capabilities/sync_access?tenant=default",
            admin_token,
        )
        assert mismatched_delete.status_code == 409
        assert mismatched_delete.json()["detail"] == "CAPABILITY_TENANT_MISMATCH"
        assert (
            await async_db_test.execute(
                select(UserCapability).where(UserCapability.user_id == user_id)
            )
        ).scalars().all() == rows

        missing_tenant_scoped_delete = authenticated_request(
            shared_auth_api_client,
            "DELETE",
            "/auth/admin/users/-1/capabilities/sync_access?tenant=acme",
            admin_token,
        )
        assert missing_tenant_scoped_delete.status_code == 404
        assert missing_tenant_scoped_delete.json()["detail"] == "USER_NOT_FOUND"

        invalid_tenant_delete = authenticated_request(
            shared_auth_api_client,
            "DELETE",
            f"/auth/admin/users/{user_id}/capabilities/sync_access",
            admin_token,
            params={"tenant": "acme\x00"},
        )
        assert invalid_tenant_delete.status_code == 400
        assert invalid_tenant_delete.json()["detail"] == "INVALID_TENANT"

        disabled_admin = authenticated_request(
            shared_auth_api_client,
            "PUT",
            f"/auth/admin/users/{admin_user.id}/capabilities/sync_access",
            admin_token,
            json={"value": False},
        )
        assert disabled_admin.status_code == 200

        filtered = authenticated_request(
            shared_auth_api_client,
            "GET",
            "/auth/admin/users?capability=sync_access",
            admin_token,
        )
        assert filtered.status_code == 200
        filtered_emails = {user["email"] for user in filtered.json()}
        assert "capability-target@example.com" in filtered_emails
        assert admin_user.email not in filtered_emails

        deleted = authenticated_request(
            shared_auth_api_client,
            "DELETE",
            f"/auth/admin/users/{user_id}/capabilities/sync_access?tenant=acme",
            admin_token,
        )
        deleted_again = authenticated_request(
            shared_auth_api_client,
            "DELETE",
            f"/auth/admin/users/{user_id}/capabilities/sync_access?tenant=acme",
            admin_token,
        )
        assert deleted.status_code == 204
        assert deleted_again.status_code == 204
        assert (
            await async_db_test.execute(
                select(UserCapability).where(UserCapability.user_id == user_id)
            )
        ).scalars().all() == []

        delete_missing_without_tenant = authenticated_request(
            shared_auth_api_client,
            "DELETE",
            "/auth/admin/users/-1/capabilities/sync_access",
            admin_token,
        )
        assert delete_missing_without_tenant.status_code == 204

    async def test_deleting_user_cascades_capabilities(
        self, shared_auth_api_client, admin_user, admin_token, async_db_test
    ):
        from sqlalchemy import select

        from fast_domain.auth.models import UserCapability

        created = authenticated_request(
            shared_auth_api_client,
            "POST",
            "/auth/admin/users",
            admin_token,
            json={
                "email": "capability-cascade@example.com",
                "password": "password123",
                "display_name": "Capability Cascade",
                "role": "user",
                "tenant": "default",
            },
        )
        assert created.status_code == 201
        user_id = created.json()["id"]
        set_response = authenticated_request(
            shared_auth_api_client,
            "PUT",
            f"/auth/admin/users/{user_id}/capabilities/cascade_test",
            admin_token,
            json={"value": True},
        )
        assert set_response.status_code == 200

        deleted = authenticated_request(
            shared_auth_api_client,
            "DELETE",
            f"/auth/admin/users/{user_id}",
            admin_token,
        )
        assert deleted.status_code == 204
        rows = (
            await async_db_test.execute(
                select(UserCapability).where(UserCapability.user_id == user_id)
            )
        ).scalars().all()
        assert rows == []

    async def test_admin_create_user_requires_admin(self, shared_auth_api_client):
        regular_user = create_test_user_with_role(
            shared_auth_api_client,
            email="regular-admin-create@example.com",
            role="user",
        )
        shared_auth_api_client.cookies.clear()

        unauthenticated = shared_auth_api_client.post(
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
            shared_auth_api_client,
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

    async def test_admin_can_create_user_with_role(self, shared_auth_api_client, admin_user, admin_token):

        response = authenticated_request(
            shared_auth_api_client,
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

        login_response = shared_auth_api_client.post(
            "/auth/login",
            data={
                "username": "editor-created@example.com",
                "password": "password123",
            },
        )
        assert login_response.status_code == 400

    async def test_admin_create_stores_a_hash_that_verifies(
        self, shared_auth_api_client, admin_user, admin_token, async_db_test
    ):
        from sqlalchemy import select

        from fast_domain.auth.manager import get_password_helper
        from fast_domain.auth.models import User

        response = authenticated_request(
            shared_auth_api_client,
            "POST",
            "/auth/admin/users",
            admin_token,
            json={
                "email": "hashed-admin-created@example.com",
                "password": "password123",
                "display_name": "Hashed Created",
                "role": "editor",
                "tenant": "default",
            },
        )
        assert response.status_code == 201

        stored = (
            await async_db_test.execute(select(User).where(User.id == response.json()["id"]))
        ).scalar_one()
        assert stored.hashed_password.startswith("$argon2id$")
        verified, _ = get_password_helper().verify_and_update("password123", stored.hashed_password)
        assert verified is True

    async def test_admin_create_duplicate_email_race_is_reported_as_already_exists(
        self, shared_auth_api_client, admin_user, monkeypatch, admin_token
    ):
        from fast_domain.auth.manager import TenantScopedUserDatabase

        async def fail_create(self, create_dict):
            raise_integrity_error("UNIQUE constraint failed")

        monkeypatch.setattr(TenantScopedUserDatabase, "create", fail_create)

        response = authenticated_request(
            shared_auth_api_client,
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

    async def test_admin_create_non_unique_integrity_error_is_not_reported_as_already_exists(
        self, shared_auth_api_client, admin_user, monkeypatch, admin_token
    ):
        from sqlalchemy.exc import IntegrityError

        from fast_domain.auth.manager import TenantScopedUserDatabase

        async def fail_create(self, create_dict):
            raise_integrity_error("NOT NULL constraint failed: auth_users.token_version")

        monkeypatch.setattr(TenantScopedUserDatabase, "create", fail_create)

        with pytest.raises(IntegrityError):
            authenticated_request(
                shared_auth_api_client,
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

    async def test_admin_create_rejects_admin_role_outside_default_tenant(self, shared_auth_api_client, admin_user, admin_token):

        rejected = authenticated_request(
            shared_auth_api_client,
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
            shared_auth_api_client,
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

    @pytest.mark.parametrize("role_suffix", ["\x00", "\u200b"])
    async def test_admin_create_rejects_admin_role_with_invisible_suffix_outside_default_tenant(
        self, shared_auth_api_client, admin_user, role_suffix, admin_token
    ):
        """Regression test for issue #388: a control or zero-width character appended
        to "admin" used to survive normalize_role() unchanged, so it read as a
        non-"admin" role string and slipped past the ADMIN_ROLE_REQUIRES_DEFAULT_TENANT
        gate while still ranking as admin everywhere ROLE_RANK is consulted."""

        response = authenticated_request(
            shared_auth_api_client,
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

    async def test_admin_create_rejects_superuser_or_verified_fields(self, shared_auth_api_client, admin_user, admin_token):

        response = authenticated_request(
            shared_auth_api_client,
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

    async def test_admin_list_users_requires_admin(self, shared_auth_api_client, admin_user, admin_token):
        create_test_user_with_role(
            shared_auth_api_client,
            email="list-regular@example.com",
            role="user",
        )
        regular_user = create_test_user_with_role(
            shared_auth_api_client,
            email="list-user@example.com",
            role="user",
        )
        shared_auth_api_client.cookies.clear()

        unauthenticated = shared_auth_api_client.get("/auth/admin/users")
        assert unauthenticated.status_code == 401

        forbidden = authenticated_request(
            shared_auth_api_client,
            "GET",
            "/auth/admin/users",
            regular_user["access_token"],
        )
        assert forbidden.status_code == 403

        allowed = authenticated_request(
            shared_auth_api_client,
            "GET",
            "/auth/admin/users",
            admin_token,
        )
        assert allowed.status_code == 200
        emails = {item["email"] for item in allowed.json()}
        assert admin_user.email in emails
        assert "list-user@example.com" in emails

    async def test_admin_list_users_rejects_nul_byte_tenant_filter(self, shared_auth_api_client, admin_user, admin_token):
        """Regression test for issue #388: normalize_tenant() rejecting a NUL byte
        must surface as 400, not an unhandled 500, since admin_list_users() calls it
        directly on the query param outside any try/except."""

        response = authenticated_request(
            shared_auth_api_client,
            "GET",
            "/auth/admin/users",
            admin_token,
            params={"tenant": "acme\x00"},
        )
        assert response.status_code == 400

    async def test_admin_can_update_user_role_fields(self, shared_auth_api_client, admin_user, admin_token):
        managed_user = create_test_user_with_role(
            shared_auth_api_client,
            email="managed-user@example.com",
            role="user",
        )

        response = authenticated_request(
            shared_auth_api_client,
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

        login_response = shared_auth_api_client.post(
            "/auth/login",
            data={
                "username": "managed-user@example.com",
                "password": "testpass123",
            },
        )
        assert login_response.status_code == 400

    @pytest.mark.parametrize(
        "payload",
        [
            {"display_name": None},
            {"role": None},
            {"is_active": None},
        ],
    )
    async def test_admin_update_rejects_null_for_non_nullable_fields(
        self, shared_auth_api_client, admin_user, payload, admin_token
    ):
        managed_user = create_test_user_with_role(
            shared_auth_api_client,
            email="managed-null-update@example.com",
            role="user",
        )

        response = authenticated_request(
            shared_auth_api_client,
            "PATCH",
            f"/auth/admin/users/{managed_user['user']['id']}",
            admin_token,
            json=payload,
        )

        assert response.status_code == 422

    async def test_admin_update_rejects_admin_role_outside_default_tenant(self, shared_auth_api_client, admin_user, admin_token):

        created = authenticated_request(
            shared_auth_api_client,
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
            shared_auth_api_client,
            "PATCH",
            f"/auth/admin/users/{user_id}",
            admin_token,
            json={"role": "admin"},
        )
        assert response.status_code == 400
        assert response.json()["detail"] == "ADMIN_ROLE_REQUIRES_DEFAULT_TENANT"

    async def test_admin_update_rejects_admin_role_with_nul_byte_outside_default_tenant(
        self, shared_auth_api_client, admin_user, admin_token
    ):
        """Regression test for issue #388, update path: a NUL-byte-suffixed "admin"
        role must not slip past the ADMIN_ROLE_REQUIRES_DEFAULT_TENANT gate the way
        test_admin_create_rejects_admin_role_with_invisible_suffix_outside_default_tenant
        covers for creation."""

        created = authenticated_request(
            shared_auth_api_client,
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
            shared_auth_api_client,
            "PATCH",
            f"/auth/admin/users/{user_id}",
            admin_token,
            json={"role": "admin\x00"},
        )
        assert response.status_code == 400

    async def test_admin_update_rejects_superuser_or_verified_fields(self, shared_auth_api_client, admin_user, admin_token):
        managed_user = create_test_user_with_role(
            shared_auth_api_client,
            email="managed-user-invalid-update@example.com",
            role="user",
        )

        response = authenticated_request(
            shared_auth_api_client,
            "PATCH",
            f"/auth/admin/users/{managed_user['user']['id']}",
            admin_token,
            json={
                "is_superuser": True,
                "is_verified": True,
            },
        )
        assert response.status_code == 422

    async def test_admin_delete_user_forbids_self_delete(self, shared_auth_api_client, admin_user, admin_token):

        response = authenticated_request(
            shared_auth_api_client,
            "DELETE",
            f"/auth/admin/users/{admin_user.id}",
            admin_token,
        )
        assert response.status_code == 400

    async def test_admin_can_delete_other_user(self, shared_auth_api_client, admin_user, admin_token):
        managed_user = create_test_user_with_role(
            shared_auth_api_client,
            email="delete-me@example.com",
            role="user",
        )

        response = authenticated_request(
            shared_auth_api_client,
            "DELETE",
            f"/auth/admin/users/{managed_user['user']['id']}",
            admin_token,
        )
        assert response.status_code == 204

        login_response = shared_auth_api_client.post(
            "/auth/login",
            data={
                "username": "delete-me@example.com",
                "password": "testpass123",
            },
        )
        assert login_response.status_code == 400

    async def test_admin_delete_user_revokes_previously_issued_token(self, shared_auth_api_client, admin_user, admin_token):
        """Regression test for issue #387: a JWT issued before a deletion must stop
        working immediately, not just prevent a fresh login with that account's
        password. Replaying the token was the gap the prior delete test missed."""
        victim = create_test_user_with_role(
            shared_auth_api_client,
            email="victim@example.com",
            role="user",
        )
        victim_token = victim["access_token"]

        stale_check = authenticated_request(shared_auth_api_client, "GET", "/auth/me", victim_token)
        assert stale_check.status_code == 200

        response = authenticated_request(
            shared_auth_api_client,
            "DELETE",
            f"/auth/admin/users/{victim['user']['id']}",
            admin_token,
        )
        assert response.status_code == 204

        stale_response = authenticated_request(shared_auth_api_client, "GET", "/auth/me", victim_token)
        assert stale_response.status_code == 401


    async def test_admin_create_without_tenant_returns_422(self, shared_auth_api_client, admin_token):
        response = authenticated_request(
            shared_auth_api_client,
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

    async def test_admin_create_with_explicit_tenant_isolates_duplicate_email(
        self,
        shared_auth_api_client,
        admin_token,
        test_user,
    ):
        response = authenticated_request(
            shared_auth_api_client,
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
            shared_auth_api_client,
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

        default_mount_login = shared_auth_api_client.post(
            "/auth/login",
            data={
                "username": test_user.email,
                "password": "other-tenant-password",
            },
        )
        assert default_mount_login.status_code == 400

        default_mount_original_login = shared_auth_api_client.post(
            "/auth/login",
            data={
                "username": test_user.email,
                "password": "testpass123",
            },
        )
        assert default_mount_original_login.status_code == 200

    async def test_admin_update_rejects_tenant_field(self, shared_auth_api_client, admin_token):
        managed_user = create_test_user_with_role(
            shared_auth_api_client,
            email="tenant-update-target@example.com",
            role="user",
        )

        response = authenticated_request(
            shared_auth_api_client,
            "PATCH",
            f"/auth/admin/users/{managed_user['user']['id']}",
            admin_token,
            json={"tenant": "acme"},
        )
        assert response.status_code == 422

    async def test_admin_list_users_filters_by_tenant(
        self,
        shared_auth_api_client,
        admin_token,
        admin_user,
    ):
        created = authenticated_request(
            shared_auth_api_client,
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
            shared_auth_api_client,
            "GET",
            "/auth/admin/users?tenant=acme",
            admin_token,
        )
        assert filtered.status_code == 200
        emails = {item["email"] for item in filtered.json()}
        assert emails == {"acme-listed@example.com"}

        default_only = authenticated_request(
            shared_auth_api_client,
            "GET",
            "/auth/admin/users?tenant=default",
            admin_token,
        )
        assert default_only.status_code == 200
        default_emails = {item["email"] for item in default_only.json()}
        assert "acme-listed@example.com" not in default_emails
        assert admin_user.email in default_emails

        every_tenant = authenticated_request(
            shared_auth_api_client,
            "GET",
            "/auth/admin/users",
            admin_token,
        )
        assert every_tenant.status_code == 200
        every_emails = {item["email"] for item in every_tenant.json()}
        assert "acme-listed@example.com" in every_emails
        assert admin_user.email in every_emails

class TestAuthOpenAPIContract:
    @pytest.mark.parametrize(
        "schema_name",
        [
            pytest.param("AdminUserCreate", id="admin-create"),
            pytest.param("AdminUserUpdate", id="admin-update"),
            pytest.param("MeResponse", id="me-response"),
        ],
    )
    def test_auth_user_schemas_do_not_expose_superuser_or_verified(
        self,
        openapi_schema,
        schema_name,
    ):
        properties = openapi_schema["components"]["schemas"][schema_name]["properties"]

        assert "is_superuser" not in properties
        assert "is_verified" not in properties
