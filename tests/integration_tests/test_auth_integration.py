"""Integration tests for FastAPI Users authentication."""

from datetime import datetime

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI

from fast_domain.testing import authenticated_request, create_test_user_with_role


def _generate_rsa_key_pair() -> tuple[str, str]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    public_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")
    return private_pem, public_pem


def _configured_auth_client(auth_client_factory, test_config, auth_config: dict):
    from fast_domain.auth.api.routes import create_auth_router

    auth_config = {**auth_config, "allow_user_registration": True}
    test_config.auth.enable = True
    for key, value in auth_config.items():
        setattr(test_config.auth, key, value)

    app = FastAPI()
    app.include_router(create_auth_router())
    return auth_client_factory(app, auth_config=auth_config)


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
    async def test_register_lowercases_email_and_allows_login_with_either_case(self, auth_api_client):
        register_response = auth_api_client.post(
            "/auth/register",
            json={
                "email": "Foo@Example.com",
                "password": "SecurePassword123!",
                "display_name": "Foo User",
            },
        )
        assert register_response.status_code == 201
        assert register_response.json()["email"] == "foo@example.com"

        mixed_case_login = auth_api_client.post(
            "/auth/login",
            data={"username": "Foo@Example.com", "password": "SecurePassword123!"},
        )
        assert mixed_case_login.status_code == 200

        lower_case_login = auth_api_client.post(
            "/auth/login",
            data={"username": "foo@example.com", "password": "SecurePassword123!"},
        )
        assert lower_case_login.status_code == 200

    @pytest.mark.asyncio
    async def test_register_duplicate_email_fails_case_insensitively(self, auth_api_client):
        first = auth_api_client.post(
            "/auth/register",
            json={
                "email": "Case@Example.com",
                "password": "SecurePassword123!",
                "display_name": "Case User",
            },
        )
        assert first.status_code == 201

        second = auth_api_client.post(
            "/auth/register",
            json={
                "email": "case@example.com",
                "password": "AnotherPassword123!",
                "display_name": "Duplicate Case User",
            },
        )
        assert second.status_code == 400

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


class TestAccessTokenContract:
    @pytest.mark.asyncio
    async def test_login_response_exposes_expiration_metadata(
        self,
        auth_client_factory,
        test_config,
    ):
        client = _configured_auth_client(
            auth_client_factory,
            test_config,
            {
                "secret_key": "expiration-test-secret-with-at-least-32-bytes",
                "access_token_expire_minutes": 60,
                "access_token_issuer": "mine-api",
                "access_token_audience": "mine-dashboard",
            },
        )
        create_test_user_with_role(
            client,
            email="expiration-user@example.com",
            password="password123",
            role="user",
        )

        response = client.post(
            "/auth/login",
            data={
                "username": "expiration-user@example.com",
                "password": "password123",
            },
        )

        assert response.status_code == 200
        data = response.json()
        payload = jwt.decode(
            data["access_token"],
            "expiration-test-secret-with-at-least-32-bytes",
            algorithms=["HS256"],
            audience="mine-dashboard",
            issuer="mine-api",
        )
        expires_at = datetime.fromisoformat(data["expires_at"].replace("Z", "+00:00"))

        assert 0 < data["expires_in"] <= 60 * 60
        assert data["expires_in"] >= 60 * 60 - 5
        assert int(expires_at.timestamp()) == payload["exp"]

    @pytest.mark.asyncio
    async def test_login_token_includes_configured_client_validation_claims(
        self,
        auth_client_factory,
        test_config,
    ):
        client = _configured_auth_client(
            auth_client_factory,
            test_config,
            {
                "secret_key": "claim-test-secret-with-at-least-32-bytes",
                "access_token_issuer": "mine-api",
                "access_token_audience": "mine-dashboard",
                "access_token_include_iat": True,
                "access_token_include_role": True,
            },
        )
        auth_data = create_test_user_with_role(
            client,
            email="claim-user@example.com",
            password="password123",
            role="user",
        )

        payload = jwt.decode(
            auth_data["access_token"],
            "claim-test-secret-with-at-least-32-bytes",
            algorithms=["HS256"],
            audience="mine-dashboard",
            issuer="mine-api",
        )

        assert payload["sub"] == str(auth_data["user"]["id"])
        assert payload["aud"] == "mine-dashboard"
        assert payload["iss"] == "mine-api"
        assert payload["role"] == "user"
        assert "iat" in payload
        assert "exp" in payload

        response = authenticated_request(client, "GET", "/auth/me", auth_data["access_token"])
        assert response.status_code == 200
        assert response.json()["email"] == "claim-user@example.com"

    @pytest.mark.asyncio
    async def test_rs256_token_validates_with_public_key_and_jwks(
        self,
        auth_client_factory,
        test_config,
    ):
        private_key, public_key = _generate_rsa_key_pair()
        client = _configured_auth_client(
            auth_client_factory,
            test_config,
            {
                "algorithm": "RS256",
                "private_key": private_key,
                "public_key": public_key,
                "secret_key": "rs256-reset-token-hmac-secret",
                "key_id": "mine-api-2026-05",
                "access_token_issuer": "mine-api",
                "access_token_audience": "mine-dashboard",
                "access_token_include_role": True,
            },
        )
        auth_data = create_test_user_with_role(
            client,
            email="rs-user@example.com",
            password="password123",
            role="user",
        )

        header = jwt.get_unverified_header(auth_data["access_token"])
        payload = jwt.decode(
            auth_data["access_token"],
            public_key,
            algorithms=["RS256"],
            audience="mine-dashboard",
            issuer="mine-api",
        )

        assert header["kid"] == "mine-api-2026-05"
        assert payload["role"] == "user"

        me_response = authenticated_request(client, "GET", "/auth/me", auth_data["access_token"])
        assert me_response.status_code == 200
        assert me_response.json()["email"] == "rs-user@example.com"

        jwks_response = client.get("/.well-known/jwks.json")
        assert jwks_response.status_code == 200
        assert jwks_response.headers["cache-control"] == "public, max-age=300"

        jwk = jwks_response.json()["keys"][0]
        assert jwk["kty"] == "RSA"
        assert jwk["use"] == "sig"
        assert jwk["alg"] == "RS256"
        assert jwk["kid"] == "mine-api-2026-05"
        assert "n" in jwk
        assert "e" in jwk
        assert "d" not in jwk

    def test_rs256_assembly_fails_without_token_secret(self, test_config):
        from fast_domain.auth.config import AuthProductionConfigError

        private_key, public_key = _generate_rsa_key_pair()
        test_config.auth.enable = True
        test_config.auth.algorithm = "RS256"
        test_config.auth.private_key = private_key
        test_config.auth.public_key = public_key
        test_config.auth.secret_key = None

        with pytest.raises(AuthProductionConfigError) as exc_info:
            test_config.validate_http_security()

        assert "config.auth.secret_key" in str(exc_info.value)
        assert "password-reset and verification tokens" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_rs256_me_without_credentials_returns_401_not_500(
        self,
        auth_client_factory,
        test_config,
    ):
        private_key, public_key = _generate_rsa_key_pair()
        client = _configured_auth_client(
            auth_client_factory,
            test_config,
            {
                "algorithm": "RS256",
                "private_key": private_key,
                "public_key": public_key,
                "secret_key": "rs256-reset-token-hmac-secret",
            },
        )

        response = client.get("/auth/me")

        assert response.status_code == 401

    def test_jwks_route_is_not_registered_for_hs256(
        self,
        auth_client_factory,
        test_config,
    ):
        client = _configured_auth_client(
            auth_client_factory,
            test_config,
            {
                "secret_key": "hs-test-secret",
                "algorithm": "HS256",
            },
        )

        response = client.get("/.well-known/jwks.json")

        assert response.status_code == 404


class TestLoginRateLimitContract:
    @staticmethod
    def _rate_limited_client(auth_client_factory, test_config):
        from fast_domain.auth.rate_limit import reset_login_rate_limit_store

        reset_login_rate_limit_store()
        return _configured_auth_client(
            auth_client_factory,
            test_config,
            {
                "login_rate_limit_enabled": True,
                "login_rate_limit_store": "memory",
                "login_rate_limit_window_seconds": 60,
                "login_rate_limit_max_failed_by_email": 0,
                "login_rate_limit_max_failed_by_ip": 0,
                "login_rate_limit_max_failed_by_email_ip": 2,
            },
        )

    def test_failed_logins_return_429_with_retry_after_before_password_check(
        self,
        auth_client_factory,
        test_config,
    ):
        client = self._rate_limited_client(auth_client_factory, test_config)
        create_test_user_with_role(
            client,
            email="rate-limit-user@example.com",
            password="password123",
            role="user",
        )

        for _ in range(2):
            response = client.post(
                "/auth/login",
                data={
                    "username": "rate-limit-user@example.com",
                    "password": "wrong-password",
                },
            )
            assert response.status_code == 400

        blocked_response = client.post(
            "/auth/login",
            data={
                "username": "rate-limit-user@example.com",
                "password": "password123",
            },
        )

        assert blocked_response.status_code == 429
        assert "retry-after" in blocked_response.headers
        data = blocked_response.json()
        assert data["detail"] == "Too many login attempts. Please try again later."
        assert data["retry_after"] == int(blocked_response.headers["retry-after"])
        assert data["retry_after"] > 0

    def test_successful_login_clears_email_ip_failure_counter(
        self,
        auth_client_factory,
        test_config,
    ):
        client = self._rate_limited_client(auth_client_factory, test_config)
        create_test_user_with_role(
            client,
            email="rate-limit-clear@example.com",
            password="password123",
            role="user",
        )

        first_failure = client.post(
            "/auth/login",
            data={
                "username": "rate-limit-clear@example.com",
                "password": "wrong-password",
            },
        )
        assert first_failure.status_code == 400

        success = client.post(
            "/auth/login",
            data={
                "username": "rate-limit-clear@example.com",
                "password": "password123",
            },
        )
        assert success.status_code == 200

        for _ in range(2):
            response = client.post(
                "/auth/login",
                data={
                    "username": "rate-limit-clear@example.com",
                    "password": "wrong-password",
                },
            )
            assert response.status_code == 400

        blocked_response = client.post(
            "/auth/login",
            data={
                "username": "rate-limit-clear@example.com",
                "password": "wrong-password",
            },
        )
        assert blocked_response.status_code == 429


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
