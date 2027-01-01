"""Integration tests for login, logout, cookies, /me, and profile endpoints."""

from dataclasses import replace
from datetime import datetime

import jwt
import pytest
from fastapi.testclient import TestClient

from fast_domain.testing import authenticated_request, create_test_user_with_role
from tests.support.auth import raise_integrity_error


def _configured_auth_client(auth_client_factory, test_config, auth_config: dict):
    from tests.support.auth import build_auth_app

    auth_config = {**auth_config, "allow_user_registration": True}
    test_config.auth = replace(test_config.auth, **{"enable": True, **auth_config})

    app = build_auth_app(auth_config=auth_config)
    return auth_client_factory(app, auth_config=auth_config)


class TestAuthenticationEndpoints:
    async def test_register_user(self, shared_auth_api_client):
        response = shared_auth_api_client.post(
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

    async def test_register_stores_a_hash_that_verifies(self, shared_auth_api_client, async_db_test):
        from sqlalchemy import select

        from fast_domain.auth.manager import get_password_helper
        from fast_domain.auth.models import User

        response = shared_auth_api_client.post(
            "/auth/register",
            json={
                "email": "hashed-register@example.com",
                "password": "SecurePassword123!",
                "display_name": "Hashed Register",
            },
        )
        assert response.status_code == 201

        stored = (
            await async_db_test.execute(select(User).where(User.id == response.json()["id"]))
        ).scalar_one()
        assert stored.hashed_password.startswith("$argon2id$")
        verified, _ = get_password_helper().verify_and_update(
            "SecurePassword123!", stored.hashed_password
        )
        assert verified is True

    async def test_register_requires_display_name(self, shared_auth_api_client):
        response = shared_auth_api_client.post(
            "/auth/register",
            json={
                "email": "missing-name@example.com",
                "password": "SecurePassword123!",
            },
        )
        assert response.status_code == 422

    async def test_register_duplicate_email_fails(self, shared_auth_api_client, test_user):
        response = shared_auth_api_client.post(
            "/auth/register",
            json={
                "email": test_user.email,
                "password": "Password2!",
                "display_name": "Duplicate User",
            },
        )
        assert response.status_code == 400

    async def test_register_duplicate_email_race_is_reported_as_already_exists(
        self, shared_auth_api_client, monkeypatch
    ):
        from fast_domain.auth.manager import TenantScopedUserDatabase

        async def fail_create(self, create_dict):
            raise_integrity_error("UNIQUE constraint failed")

        monkeypatch.setattr(TenantScopedUserDatabase, "create", fail_create)

        response = shared_auth_api_client.post(
            "/auth/register",
            json={
                "email": "racing-user@example.com",
                "password": "Password2!",
                "display_name": "Racing User",
            },
        )
        assert response.status_code == 400
        assert response.json()["detail"] == "REGISTER_USER_ALREADY_EXISTS"

    async def test_register_non_unique_integrity_error_is_not_reported_as_already_exists(
        self, shared_auth_api_client, monkeypatch
    ):
        from sqlalchemy.exc import IntegrityError

        from fast_domain.auth.manager import TenantScopedUserDatabase

        async def fail_create(self, create_dict):
            raise_integrity_error("NOT NULL constraint failed: auth_users.token_version")

        monkeypatch.setattr(TenantScopedUserDatabase, "create", fail_create)

        with pytest.raises(IntegrityError):
            shared_auth_api_client.post(
                "/auth/register",
                json={
                    "email": "not-null-race@example.com",
                    "password": "Password2!",
                    "display_name": "Not Null Race",
                },
            )

    async def test_register_lowercases_email_and_allows_login_with_either_case(self, shared_auth_api_client):
        register_response = shared_auth_api_client.post(
            "/auth/register",
            json={
                "email": "Foo@Example.com",
                "password": "SecurePassword123!",
                "display_name": "Foo User",
            },
        )
        assert register_response.status_code == 201
        assert register_response.json()["email"] == "foo@example.com"

        mixed_case_login = shared_auth_api_client.post(
            "/auth/login",
            data={"username": "Foo@Example.com", "password": "SecurePassword123!"},
        )
        assert mixed_case_login.status_code == 200

        lower_case_login = shared_auth_api_client.post(
            "/auth/login",
            data={"username": "foo@example.com", "password": "SecurePassword123!"},
        )
        assert lower_case_login.status_code == 200

    async def test_register_duplicate_email_fails_case_insensitively(self, shared_auth_api_client):
        first = shared_auth_api_client.post(
            "/auth/register",
            json={
                "email": "Case@Example.com",
                "password": "SecurePassword123!",
                "display_name": "Case User",
            },
        )
        assert first.status_code == 201

        second = shared_auth_api_client.post(
            "/auth/register",
            json={
                "email": "case@example.com",
                "password": "AnotherPassword123!",
                "display_name": "Duplicate Case User",
            },
        )
        assert second.status_code == 400

    async def test_register_ignores_admin_role_input(self, shared_auth_api_client):
        response = shared_auth_api_client.post(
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

    async def test_login_with_valid_credentials(self, shared_auth_api_client, test_user):
        response = shared_auth_api_client.post(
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

    async def test_login_with_invalid_credentials_fails(self, shared_auth_api_client):
        response = shared_auth_api_client.post(
            "/auth/login",
            data={
                "username": "nonexistent@example.com",
                "password": "WrongPassword",
            },
        )
        assert response.status_code == 400

    async def test_get_current_user_with_valid_token(self, shared_auth_api_client, test_user, user_token):
        token = user_token

        response = authenticated_request(shared_auth_api_client, "GET", "/auth/me", token)
        assert response.status_code == 200
        data = response.json()
        assert data["email"] == test_user.email
        assert data["display_name"] == test_user.display_name
        assert data["tenant"] == "default"
        assert "avatar_url" in data
        assert "bio" in data
        assert "is_superuser" not in data
        assert "is_verified" not in data

    async def test_get_current_user_without_token_fails(self, shared_auth_api_client):
        response = shared_auth_api_client.get("/auth/me")
        assert response.status_code == 401

    async def test_logout_all_revokes_existing_tokens_and_allows_a_new_login(
        self,
        auth_client_factory,
        test_config,
    ):
        client = _configured_auth_client(
            auth_client_factory,
            test_config,
            {
                "secret_key": "logout-all-test-secret-with-at-least-32-bytes",
                "enable_cookie": False,
            },
        )
        auth_data = create_test_user_with_role(
            client,
            email="logout-all@example.com",
            password="password123",
        )

        logout = authenticated_request(
            client,
            "POST",
            "/auth/logout-all",
            auth_data["access_token"],
        )

        assert logout.status_code == 200
        assert logout.json() == {
            "success": True,
            "message": "Successfully logged out everywhere",
        }
        revoked = authenticated_request(
            client,
            "GET",
            "/auth/me",
            auth_data["access_token"],
        )
        assert revoked.status_code == 401

        new_login = client.post(
            "/auth/login",
            data={"username": "logout-all@example.com", "password": "password123"},
        )
        assert new_login.status_code == 200
        new_token = new_login.json()["access_token"]
        assert authenticated_request(client, "GET", "/auth/me", new_token).status_code == 200

    async def test_logout_all_requires_authentication(self, shared_auth_api_client):
        response = shared_auth_api_client.post("/auth/logout-all")

        assert response.status_code == 401


class TestAccessTokenContract:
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

    async def test_rs256_token_validates_with_public_key_and_jwks(
        self,
        auth_client_factory,
        test_config,
        rsa_key_pair,
    ):
        private_key, public_key = rsa_key_pair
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

    def test_rs256_assembly_fails_without_token_secret(self, test_config, rsa_key_pair):
        from fast_domain.auth.config import AuthProductionConfigError

        private_key, public_key = rsa_key_pair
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

    def test_rs256_assembly_fails_when_public_key_is_actually_a_private_key(
        self, test_config, rsa_key_pair
    ):
        """Regression test for issue #381: pointing config.auth.public_key at
        the private key PEM (e.g. by mixing up FAST_DOMAIN_AUTH_PRIVATE_KEY /
        FAST_DOMAIN_AUTH_PUBLIC_KEY) must fail configuration validation
        instead of coming up and serving the private key from
        /.well-known/jwks.json."""
        from fast_domain.auth.config import AuthProductionConfigError

        private_key, _public_key = rsa_key_pair
        test_config.auth.enable = True
        test_config.auth.algorithm = "RS256"
        test_config.auth.private_key = private_key
        test_config.auth.public_key = private_key
        test_config.auth.secret_key = "rs256-reset-token-hmac-secret"

        with pytest.raises(AuthProductionConfigError) as exc_info:
            test_config.validate_http_security()

        assert "config.auth.public_key" in str(exc_info.value)

    async def test_rs256_me_without_credentials_returns_401_not_500(
        self,
        auth_client_factory,
        test_config,
        rsa_key_pair,
    ):
        private_key, public_key = rsa_key_pair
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
                "secret_key": "hs-test-secret-that-is-at-least-32-bytes",
                "algorithm": "HS256",
            },
        )

        response = client.get("/.well-known/jwks.json")

        assert response.status_code == 404


class TestRegistrationRateLimit:
    async def test_registration_rate_limit_covers_each_auth_mount(
        self,
        auth_client_factory,
        test_config,
    ):
        from tests.support.auth import two_tenant_mounts

        client = _configured_auth_client(
            auth_client_factory,
            test_config,
            {
                "login_rate_limit_trust_forwarded_for": True,
                "registration_rate_limit_enabled": True,
                "registration_rate_limit_limit": 1,
                "registration_rate_limit_window_seconds": 60,
                "tenant_mounts": two_tenant_mounts(),
            },
        )

        for index, path in enumerate(("/auth/register", "/a/auth/register", "/b/auth/register")):
            headers = {"X-Forwarded-For": f"203.0.113.{index + 20}"}
            payload = {
                "email": f"registration-{index}@example.com",
                "password": "SecurePassword123!",
                "display_name": "New User",
            }
            first = client.post(path, json=payload, headers=headers)
            blocked = client.post(
                path,
                json={**payload, "email": f"blocked-{index}@example.com"},
                headers=headers,
            )

            assert first.status_code == 201
            assert blocked.status_code == 429
            assert blocked.json()["detail"] == "Too many requests. Please try again later."
            assert blocked.json()["retry_after"] == int(blocked.headers["retry-after"])

    @pytest.mark.parametrize(
        "forwarded", [False, True], ids=["peer-address", "trusted-forwarded-for"]
    )
    async def test_registration_rate_limit_counts_ipv6_clients_per_network(
        self,
        auth_client_factory,
        test_config,
        forwarded,
    ):
        app = _configured_auth_client(
            auth_client_factory,
            test_config,
            {
                "login_rate_limit_trust_forwarded_for": forwarded,
                "registration_rate_limit_enabled": True,
                "registration_rate_limit_limit": 2,
                "registration_rate_limit_window_seconds": 60,
            },
        ).app

        def register(index: int, address: str):
            client = (
                TestClient(app, headers={"X-Forwarded-For": address})
                if forwarded
                else TestClient(app, client=(address, 50000))
            )
            return client.post(
                "/auth/register",
                json={
                    "email": f"ipv6-registration-{index}@example.com",
                    "password": "SecurePassword123!",
                    "display_name": "New User",
                },
            )

        addresses = [
            "2001:db8:0:1::1",
            "2001:db8:0:1::2",
            "2001:db8:0:1:ffff:ffff:ffff:ffff",
            "2001:db8:0:2::1",
        ]
        responses = [register(index, address) for index, address in enumerate(addresses)]

        assert [response.status_code for response in responses] == [201, 201, 429, 201]

    async def test_registration_rate_limit_is_disabled_by_default(
        self,
        auth_client_factory,
        test_config,
    ):
        client = _configured_auth_client(auth_client_factory, test_config, {})

        assert test_config.auth.registration_rate_limit_enabled is False
        for index in range(6):
            response = client.post(
                "/auth/register",
                json={
                    "email": f"unlimited-{index}@example.com",
                    "password": "SecurePassword123!",
                    "display_name": "New User",
                },
            )
            assert response.status_code == 201


class TestLoginRateLimitContract:
    @staticmethod
    def _rate_limited_client(auth_client_factory, test_config):
        return _configured_auth_client(
            auth_client_factory,
            test_config,
            {
                "login_rate_limit_enabled": True,
                "rate_limit_store": "memory",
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

    def test_device_cookie_exempts_email_bucket_until_its_device_limit(
        self,
        auth_client_factory,
        test_config,
    ):
        client = _configured_auth_client(
            auth_client_factory,
            test_config,
            {
                "enable_cookie": False,
                "cookie_secure": True,
                "cookie_samesite": "strict",
                "login_rate_limit_enabled": True,
                "rate_limit_store": "memory",
                "login_rate_limit_window_seconds": 60,
                "login_rate_limit_max_failed_by_email": 2,
                "login_rate_limit_max_failed_by_ip": 100,
                "login_rate_limit_max_failed_by_email_ip": 100,
                "login_rate_limit_trust_forwarded_for": True,
            },
        )
        registration = client.post(
            "/auth/register",
            json={
                "email": "device-login@example.com",
                "password": "password123",
                "display_name": "Device Login",
            },
        )
        assert registration.status_code == 201
        initial_login = client.post(
            "/auth/login",
            data={"username": "device-login@example.com", "password": "password123"},
            headers={"X-Forwarded-For": "203.0.113.10"},
        )

        assert initial_login.status_code == 200
        device_cookie = client.cookies.get("login_device_cookie")
        device_cookie_header = next(
            (
                value
                for value in initial_login.headers.get_list("set-cookie")
                if value.startswith("login_device_cookie=")
            ),
            None,
        )

        client.cookies.clear()
        for forwarded_for in ("203.0.113.11", "203.0.113.12"):
            failure = client.post(
                "/auth/login",
                data={"username": "device-login@example.com", "password": "wrong"},
                headers={"X-Forwarded-For": forwarded_for},
            )
            assert failure.status_code == 400

        without_device = client.post(
            "/auth/login",
            data={"username": "device-login@example.com", "password": "password123"},
            headers={"X-Forwarded-For": "203.0.113.13"},
        )
        assert without_device.status_code == 429

        device_headers = {"X-Forwarded-For": "203.0.113.14"}
        if device_cookie is not None:
            device_headers["Cookie"] = f"login_device_cookie={device_cookie}"
        with_device = client.post(
            "/auth/login",
            data={"username": "device-login@example.com", "password": "password123"},
            headers=device_headers,
        )
        assert with_device.status_code == 200
        assert device_cookie is not None
        assert device_cookie_header is not None
        assert "HttpOnly" in device_cookie_header
        assert "Path=/auth/login" in device_cookie_header
        assert "SameSite=strict" in device_cookie_header
        assert "Secure" in device_cookie_header
        assert "Max-Age=2592000" in device_cookie_header
        updated_device_cookie_header = next(
            value
            for value in with_device.headers.get_list("set-cookie")
            if value.startswith("login_device_cookie=")
        )
        updated_device_cookie = updated_device_cookie_header.split(";", 1)[0].partition("=")[2]
        assert updated_device_cookie != device_cookie

        for _ in range(5):
            failed_password = client.post(
                "/auth/login",
                data={"username": "device-login@example.com", "password": "wrong"},
                headers={
                    "X-Forwarded-For": "203.0.113.15",
                    "Cookie": f"login_device_cookie={updated_device_cookie}",
                },
            )
            assert failed_password.status_code == 400
        after_device_limit = client.post(
            "/auth/login",
            data={"username": "device-login@example.com", "password": "password123"},
            headers={
                "X-Forwarded-For": "203.0.113.16",
                "Cookie": f"login_device_cookie={updated_device_cookie}",
            },
        )
        assert after_device_limit.status_code == 429
        assert after_device_limit.json()["detail"] == without_device.json()["detail"]
        assert "retry_after" in after_device_limit.json()
        assert "retry-after" in after_device_limit.headers

    @pytest.mark.parametrize(
        "malform",
        [
            pytest.param(
                lambda cookie: cookie[:-40] + "!!" + cookie[-40:],
                id="junk-in-signature",
            ),
            pytest.param(lambda cookie: cookie + "==", id="excess-padding"),
            pytest.param(lambda cookie: cookie.replace(".", ""), id="missing-separator"),
            pytest.param(lambda cookie: cookie + "\u00e9", id="non-ascii-suffix"),
            pytest.param(lambda cookie: "\u00e9.\u00e9", id="non-ascii-only"),
        ],
    )
    def test_malformed_device_cookie_gives_no_exemption_and_no_error(
        self,
        auth_client_factory,
        test_config,
        malform,
    ):
        client = _configured_auth_client(
            auth_client_factory,
            test_config,
            {
                "enable_cookie": False,
                "login_rate_limit_enabled": True,
                "rate_limit_store": "memory",
                "login_rate_limit_window_seconds": 60,
                "login_rate_limit_max_failed_by_email": 2,
                "login_rate_limit_max_failed_by_ip": 100,
                "login_rate_limit_max_failed_by_email_ip": 100,
                "login_rate_limit_trust_forwarded_for": True,
            },
        )
        registration = client.post(
            "/auth/register",
            json={
                "email": "device-malformed@example.com",
                "password": "password123",
                "display_name": "Device Malformed",
            },
        )
        assert registration.status_code == 201
        initial_login = client.post(
            "/auth/login",
            data={"username": "device-malformed@example.com", "password": "password123"},
            headers={"X-Forwarded-For": "203.0.113.10"},
        )
        assert initial_login.status_code == 200
        device_cookie = client.cookies.get("login_device_cookie")
        assert device_cookie is not None

        client.cookies.clear()
        for forwarded_for in ("203.0.113.11", "203.0.113.12"):
            failure = client.post(
                "/auth/login",
                data={"username": "device-malformed@example.com", "password": "wrong"},
                headers={"X-Forwarded-For": forwarded_for},
            )
            assert failure.status_code == 400

        # The email bucket is full. A malformed device cookie is treated like
        # no device cookie: the login is rate limited, and it is not an error.
        malformed = malform(device_cookie).encode("latin-1")
        with_malformed = client.post(
            "/auth/login",
            data={"username": "device-malformed@example.com", "password": "password123"},
            headers={
                "X-Forwarded-For": "203.0.113.13",
                "Cookie": b"login_device_cookie=" + malformed,
            },
        )
        assert with_malformed.status_code == 429

        with_device = client.post(
            "/auth/login",
            data={"username": "device-malformed@example.com", "password": "password123"},
            headers={
                "X-Forwarded-For": "203.0.113.14",
                "Cookie": f"login_device_cookie={device_cookie}",
            },
        )
        assert with_device.status_code == 200

    def test_device_cookie_is_tenant_scoped_and_mount_names_differ(
        self,
        auth_client_factory,
        test_config,
    ):
        from tests.support.auth import two_tenant_mounts

        tenant_mounts = two_tenant_mounts()
        client = _configured_auth_client(
            auth_client_factory,
            test_config,
            {
                "secret_key": "tenant-device-login-test-secret-with-more-than-32-bytes",
                "login_rate_limit_enabled": True,
                "rate_limit_store": "memory",
                "login_rate_limit_window_seconds": 60,
                "login_rate_limit_max_failed_by_email": 1,
                "login_rate_limit_max_failed_by_ip": 100,
                "login_rate_limit_max_failed_by_email_ip": 100,
                "login_rate_limit_max_failed_by_device": 2,
                "login_rate_limit_trust_forwarded_for": True,
                "tenant_mounts": tenant_mounts,
            },
        )
        create_test_user_with_role(
            client,
            email="tenant-device@example.com",
            password="password-a",
            tenant="a",
        )
        tenant_a_device_cookie = client.cookies.get("a_login_device_cookie")
        assert tenant_a_device_cookie is not None

        create_test_user_with_role(
            client,
            email="tenant-device@example.com",
            password="password-b",
            tenant="b",
        )
        assert client.cookies.get("b_login_device_cookie") is not None
        assert "a_login_device_cookie" != "b_login_device_cookie"

        client.cookies.clear()
        failed_tenant_b_login = client.post(
            "/b/auth/login",
            data={"username": "tenant-device@example.com", "password": "wrong"},
            headers={"X-Forwarded-For": "203.0.113.20"},
        )
        assert failed_tenant_b_login.status_code == 400

        client.cookies.set(
            "b_login_device_cookie",
            tenant_a_device_cookie,
            path="/b/auth/login",
        )
        tenant_b_with_tenant_a_cookie = client.post(
            "/b/auth/login",
            data={"username": "tenant-device@example.com", "password": "password-b"},
            headers={"X-Forwarded-For": "203.0.113.21"},
        )

        assert tenant_b_with_tenant_a_cookie.status_code == 429


class TestUserRoleHierarchy:
    async def test_admin_can_access_current_user_endpoint(
        self, shared_auth_api_client, admin_user, admin_token
    ):
        token = admin_token

        response = authenticated_request(shared_auth_api_client, "GET", "/auth/me", token)
        assert response.status_code == 200
        assert response.json()["role"] == "admin"


class TestAuthDisabled:
    def test_auth_me_requires_authentication_on_default_app(self, api_client):
        response = api_client.get("/auth/me")
        assert response.status_code == 401


class TestExplicitSchemas:

    async def test_logout_returns_logout_response_schema(self, shared_auth_api_client, test_user, user_token):
        token = user_token

        response = authenticated_request(shared_auth_api_client, "POST", "/auth/logout", token)
        assert response.status_code == 200
        data = response.json()
        assert data["success"] is True
        assert data["message"] == "Successfully logged out"
        still_valid = authenticated_request(
            shared_auth_api_client,
            "GET",
            "/auth/me",
            token,
        )
        assert still_valid.status_code == 200

    async def test_profile_endpoint_updates_display_name_avatar_and_bio(self, shared_auth_api_client, test_user, user_token):
        token = user_token

        response = authenticated_request(
            shared_auth_api_client,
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

        me_response = authenticated_request(shared_auth_api_client, "GET", "/auth/me", token)
        assert me_response.status_code == 200
        me_data = me_response.json()
        assert me_data["display_name"] == "Updated User"
        assert me_data["avatar_url"] == "https://example.com/updated.png"
        assert me_data["bio"] == "Updated user bio."

    @pytest.mark.parametrize(
        ("payload", "expected_status", "response_field"),
        [
            pytest.param({"display_name": None}, 422, None, id="null-display-name"),
            pytest.param({"bio": "   "}, 200, "bio", id="blank-bio"),
            pytest.param(
                {"display_name": "Nul\x00Name"},
                400,
                None,
                id="nul-display-name",
            ),
        ],
    )
    async def test_profile_endpoint_validates_profile_updates(
        self,
        shared_auth_api_client,
        user_token,
        payload,
        expected_status,
        response_field,
    ):
        response = authenticated_request(
            shared_auth_api_client,
            "PATCH",
            "/auth/profile",
            user_token,
            json=payload,
        )

        assert response.status_code == expected_status
        if response_field is not None:
            assert response.json()[response_field] is None
