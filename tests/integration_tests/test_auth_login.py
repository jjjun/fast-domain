"""Integration tests for login, logout, cookies, /me, and profile endpoints."""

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
    async def test_register_duplicate_email_race_is_reported_as_already_exists(
        self, auth_api_client, monkeypatch
    ):
        from sqlalchemy.exc import IntegrityError

        from fast_domain.auth.manager import TenantScopedUserDatabase

        async def raise_integrity_error(self, create_dict):
            raise IntegrityError("INSERT INTO auth_users ...", {}, Exception("UNIQUE constraint failed"))

        monkeypatch.setattr(TenantScopedUserDatabase, "create", raise_integrity_error)

        response = auth_api_client.post(
            "/auth/register",
            json={
                "email": "racing-user@example.com",
                "password": "Password2!",
                "display_name": "Racing User",
            },
        )
        assert response.status_code == 400
        assert response.json()["detail"] == "REGISTER_USER_ALREADY_EXISTS"

    @pytest.mark.asyncio
    async def test_register_non_unique_integrity_error_is_not_reported_as_already_exists(
        self, auth_api_client, monkeypatch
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

        with pytest.raises(IntegrityError):
            auth_api_client.post(
                "/auth/register",
                json={
                    "email": "not-null-race@example.com",
                    "password": "Password2!",
                    "display_name": "Not Null Race",
                },
            )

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

    def test_create_test_user_with_role_lowercases_email_for_direct_insert(
        self, auth_api_client
    ):
        # A non-default role takes the direct-insert path, which bypasses the
        # manager. create_test_user_with_role logs in with the raw address, so a
        # row stored unnormalized fails here with LOGIN_BAD_CREDENTIALS.
        auth_data = create_test_user_with_role(
            auth_api_client,
            email="Direct@Example.com",
            password="SecurePassword123!",
            role="admin",
        )

        assert auth_data["user"]["email"] == "direct@example.com"
        assert auth_data["access_token"] is not None

        lower_case_login = auth_api_client.post(
            "/auth/login",
            data={"username": "direct@example.com", "password": "SecurePassword123!"},
        )
        assert lower_case_login.status_code == 200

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
        assert "sign CSRF tokens" in str(exc_info.value)
        assert "FastAPI Users manager base class" in str(exc_info.value)

    def test_rs256_assembly_fails_when_public_key_is_actually_a_private_key(self, test_config):
        """Regression test for issue #381: pointing config.auth.public_key at
        the private key PEM (e.g. by mixing up FAST_DOMAIN_AUTH_PRIVATE_KEY /
        FAST_DOMAIN_AUTH_PUBLIC_KEY) must fail configuration validation
        instead of coming up and serving the private key from
        /.well-known/jwks.json."""
        from fast_domain.auth.config import AuthProductionConfigError

        private_key, _public_key = _generate_rsa_key_pair()
        test_config.auth.enable = True
        test_config.auth.algorithm = "RS256"
        test_config.auth.private_key = private_key
        test_config.auth.public_key = private_key
        test_config.auth.secret_key = "rs256-reset-token-hmac-secret"

        with pytest.raises(AuthProductionConfigError) as exc_info:
            test_config.validate_http_security()

        assert "config.auth.public_key" in str(exc_info.value)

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
    async def test_profile_endpoint_rejects_null_display_name(self, auth_api_client, test_user):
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
            json={"display_name": None},
        )

        assert response.status_code == 422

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

    @pytest.mark.asyncio
    async def test_profile_endpoint_rejects_display_name_with_nul_byte(self, auth_api_client, test_user):
        """Regression test for issue #388: normalize_display_name() rejecting a NUL
        byte must surface as 400, not an unhandled 500, since update_profile() calls
        it directly on request input outside any prior try/except."""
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
            json={"display_name": "Nul\x00Name"},
        )

        assert response.status_code == 400
