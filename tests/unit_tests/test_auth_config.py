"""Unit tests for authentication configuration safety checks."""

import pytest

from fast_domain.auth.config import (
    AuthConfig,
    AuthProductionConfigError,
    GoogleSignupProfile,
)


def test_production_auth_requires_secret_key():
    config = AuthConfig(enable=True, secret_key=None)

    with pytest.raises(AuthProductionConfigError, match="secret_key"):
        config.validate_production_safety(exec_env="prod")


def test_production_cookie_auth_requires_secure_cookie():
    config = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        enable_cookie=True,
        cookie_secure=False,
        allow_user_registration=False,
    )

    with pytest.raises(AuthProductionConfigError, match="cookie_secure"):
        config.validate_production_safety(exec_env="production")


def test_production_public_registration_requires_explicit_opt_in():
    config = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        enable_cookie=False,
        allow_user_registration=True,
    )

    with pytest.raises(AuthProductionConfigError, match="allow_user_registration_in_production"):
        config.validate_production_safety(exec_env="prod")


def test_production_public_registration_can_be_explicitly_enabled():
    config = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        enable_cookie=True,
        cookie_secure=True,
        allow_user_registration=True,
        allow_user_registration_in_production=True,
    )

    config.validate_production_safety(exec_env="prod")


def test_auth_requires_secret_key_in_every_environment():
    config = AuthConfig(enable=True)

    with pytest.raises(AuthProductionConfigError, match="secret_key"):
        config.validate_production_safety(exec_env="test")


def test_auth_rejects_blank_tenant_in_every_environment():
    config = AuthConfig(enable=True, secret_key="test-secret", tenant="   ")

    with pytest.raises(AuthProductionConfigError, match="tenant"):
        config.validate_production_safety(exec_env="test")


def test_auth_default_tenant_is_default():
    config = AuthConfig()

    assert config.tenant == "default"


def test_login_rate_limit_is_enabled_by_default():
    config = AuthConfig(enable=True)

    assert config.login_rate_limit_enabled is True
    assert config.login_rate_limit_store == "memory"
    assert config.login_rate_limit_window_seconds == 300
    assert config.login_rate_limit_max_failed_by_email == 10
    assert config.login_rate_limit_max_failed_by_ip == 50
    assert config.login_rate_limit_max_failed_by_email_ip == 5
    assert config.login_rate_limit_redis_url is None
    assert config.login_rate_limit_trust_forwarded_for is False


def test_csrf_protection_is_enabled_by_default_for_cookie_auth():
    config = AuthConfig()

    assert config.csrf_enabled is True
    assert config.csrf_cookie_name == "csrf_token"
    assert config.csrf_trusted_origins == []
    assert config.csrf_token_ttl_seconds == 900
    assert config.csrf_trust_forwarded_origin is False


def test_samesite_none_requires_secure_even_outside_production():
    config = AuthConfig(
        enable=True,
        enable_cookie=True,
        cookie_samesite="none",
        cookie_secure=False,
    )

    with pytest.raises(AuthProductionConfigError) as exc_info:
        config.validate_production_safety(exec_env="dev")

    assert "cookie_secure" in str(exc_info.value)
    assert "cookie_samesite='none'" in str(exc_info.value)


def test_samesite_none_allows_secure_cookie():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        enable_cookie=True,
        cookie_samesite="none",
        cookie_secure=True,
    )

    config.validate_production_safety(exec_env="dev")


def test_auth_requires_at_least_one_transport():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        enable_bearer=False,
        enable_cookie=False,
    )

    with pytest.raises(AuthProductionConfigError, match="transport"):
        config.validate_production_safety(exec_env="development")


def test_default_admin_password_is_rejected_in_every_environment():
    config = AuthConfig()

    with pytest.raises(AuthProductionConfigError, match="default admin password"):
        config.validate_admin_password_for_environment(
            password="admin123",
            exec_env="development",
        )


def test_production_rs_algorithm_requires_key_pair():
    config = AuthConfig(
        enable=True,
        algorithm="RS256",
        enable_cookie=False,
        allow_user_registration=False,
    )

    with pytest.raises(AuthProductionConfigError, match="private_key"):
        config.validate_production_safety(exec_env="production")


def test_rs_algorithm_requires_token_secret_in_every_environment():
    config = AuthConfig(
        enable=True,
        algorithm="RS256",
        private_key="private-key",
        public_key="public-key",
        enable_cookie=False,
        allow_user_registration=False,
    )

    with pytest.raises(AuthProductionConfigError) as exc_info:
        config.validate_production_safety(exec_env="dev")

    assert "secret_key" in str(exc_info.value)
    assert "password-reset and verification tokens" in str(exc_info.value)


def test_rs_algorithm_rejects_default_token_secret():
    config = AuthConfig(
        enable=True,
        algorithm="RS256",
        private_key="private-key",
        public_key="public-key",
        secret_key="CHANGE_THIS_SECRET_KEY",
        enable_cookie=False,
        allow_user_registration=False,
    )

    with pytest.raises(AuthProductionConfigError, match="secret_key"):
        config.validate_production_safety(exec_env="production")


def test_production_rs_algorithm_allows_key_pair_with_token_secret():
    config = AuthConfig(
        enable=True,
        algorithm="RS256",
        private_key="private-key",
        public_key="public-key",
        secret_key="reset-token-hmac-secret",
        enable_cookie=False,
        allow_user_registration=False,
    )

    config.validate_production_safety(exec_env="production")


@pytest.mark.parametrize("exec_env", ["test", "development", "production"])
def test_google_sign_in_requires_client_id_in_every_environment(exec_env):
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_enable=True,
    )

    with pytest.raises(AuthProductionConfigError, match="google_client_id"):
        config.validate_production_safety(exec_env=exec_env)


def test_google_sign_in_requires_https_jwks_url():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_enable=True,
        google_client_id="client-id",
        google_jwks_url="http://example.com/jwks",
    )

    with pytest.raises(AuthProductionConfigError, match="google_jwks_url"):
        config.validate_production_safety(exec_env="test")


def test_google_sign_in_requires_auth_to_be_enabled():
    config = AuthConfig(
        enable=False,
        google_enable=True,
        google_client_id="client-id",
    )

    with pytest.raises(AuthProductionConfigError, match="auth.enable"):
        config.validate_production_safety(exec_env="test")


def test_google_signup_requires_google_sign_in_to_be_enabled():
    config = AuthConfig(
        google_allow_signup=True,
    )

    with pytest.raises(AuthProductionConfigError, match="google_enable"):
        config.validate_production_safety(exec_env="test")


def test_google_signup_rejects_admin_equivalent_role():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_enable=True,
        google_client_id="client-id",
        google_allow_signup=True,
        google_signup_role="admin",
    )

    with pytest.raises(AuthProductionConfigError, match="admin-equivalent"):
        config.validate_production_safety(exec_env="test")


def test_google_signup_requires_explicit_production_opt_in():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_enable=True,
        google_client_id="client-id",
        google_allow_signup=True,
    )

    with pytest.raises(
        AuthProductionConfigError,
        match="google_allow_signup_in_production",
    ):
        config.validate_production_safety(exec_env="production")


def test_google_signup_production_opt_in_is_accepted():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_enable=True,
        google_client_id="client-id",
        google_allow_signup=True,
        google_allow_signup_in_production=True,
    )

    config.validate_production_safety(exec_env="production")


@pytest.mark.parametrize("path", ["", "auth/google"])
def test_google_signup_profile_requires_absolute_non_empty_path(path):
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_client_id="client-id",
        google_signup_profiles=[
            GoogleSignupProfile(path=path, allow_signup=False),
        ],
    )

    with pytest.raises(AuthProductionConfigError, match="absolute paths"):
        config.validate_production_safety(exec_env="test")


def test_google_signup_profile_requires_auth_to_be_enabled():
    config = AuthConfig(
        google_client_id="client-id",
        google_signup_profiles=[
            GoogleSignupProfile(path="/product/auth/google", allow_signup=False),
        ],
    )

    with pytest.raises(AuthProductionConfigError, match="auth.enable"):
        config.validate_production_safety(exec_env="test")


def test_google_signup_profile_uses_global_client_id_fallback():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_client_id="global-client-id",
        google_signup_profiles=[
            GoogleSignupProfile(path="/product/auth/google", allow_signup=False),
        ],
    )

    config.validate_production_safety(exec_env="test")


def test_google_signup_profile_client_id_override_is_usable():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_signup_profiles=[
            GoogleSignupProfile(
                path="/product/auth/google",
                allow_signup=False,
                client_id="profile-client-id",
            ),
        ],
    )

    config.validate_production_safety(exec_env="test")


def test_google_signup_profile_requires_effective_client_id():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_signup_profiles=[
            GoogleSignupProfile(path="/product/auth/google", allow_signup=False),
        ],
    )

    with pytest.raises(AuthProductionConfigError, match="effective client_id"):
        config.validate_production_safety(exec_env="test")


def test_google_signup_profile_paths_must_be_unique():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_client_id="client-id",
        google_signup_profiles=[
            GoogleSignupProfile(path="/product/auth/google", allow_signup=False),
            GoogleSignupProfile(path="/product/auth/google", allow_signup=False),
        ],
    )

    with pytest.raises(AuthProductionConfigError, match="paths must be unique"):
        config.validate_production_safety(exec_env="test")


def test_google_signup_profile_rejects_legacy_path_collision():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_enable=True,
        google_client_id="client-id",
        google_signup_profiles=[
            GoogleSignupProfile(path="/auth/google/id-token", allow_signup=False),
        ],
    )

    with pytest.raises(AuthProductionConfigError, match="collides"):
        config.validate_production_safety(exec_env="test")


def test_google_signup_profile_rejects_admin_equivalent_role():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_client_id="client-id",
        google_signup_profiles=[
            GoogleSignupProfile(
                path="/product/auth/google",
                allow_signup=True,
                signup_role="admin",
            ),
        ],
    )

    with pytest.raises(AuthProductionConfigError, match="admin-equivalent"):
        config.validate_production_safety(exec_env="test")


def test_google_signup_profile_rejects_signup_role_outside_sign_in_roles():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_client_id="client-id",
        google_signup_profiles=[
            GoogleSignupProfile(
                path="/product/auth/google",
                allow_signup=True,
                signup_role="product-user",
                sign_in_roles=frozenset({"admin"}),
            ),
        ],
    )

    with pytest.raises(AuthProductionConfigError, match="sign_in_roles"):
        config.validate_production_safety(exec_env="test")


def test_google_signup_profile_accepts_normalized_signup_role_in_sign_in_roles():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_client_id="client-id",
        google_signup_profiles=[
            GoogleSignupProfile(
                path="/product/auth/google",
                allow_signup=True,
                signup_role=" product-user ",
                sign_in_roles=frozenset({" product-user ", "admin"}),
            ),
        ],
    )

    config.validate_production_safety(exec_env="test")


def test_google_signup_profile_requires_explicit_production_opt_in():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_client_id="client-id",
        google_signup_profiles=[
            GoogleSignupProfile(path="/product/auth/google", allow_signup=True),
        ],
    )

    with pytest.raises(AuthProductionConfigError, match="profile.*production"):
        config.validate_production_safety(exec_env="production")


def test_google_signup_profile_production_opt_in_is_accepted():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_client_id="client-id",
        google_signup_profiles=[
            GoogleSignupProfile(
                path="/product/auth/google",
                allow_signup=True,
                allow_signup_in_production=True,
            ),
        ],
    )

    config.validate_production_safety(exec_env="production")


def test_google_code_sign_in_requires_redirect_uris_in_production():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_enable=True,
        google_client_id="client-id",
        google_client_secret="client-secret",
    )

    with pytest.raises(AuthProductionConfigError, match="allowed_redirect_uris"):
        config.validate_production_safety(exec_env="production")


def test_google_code_sign_in_requires_https_token_endpoint_in_production():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_enable=True,
        google_client_id="client-id",
        google_token_endpoint="http://oauth.example.com/token",
        google_signup_profiles=[
            GoogleSignupProfile(
                path="/product/auth/google",
                allow_signup=False,
                client_secret="profile-client-secret",
                allowed_redirect_uris=["https://product.example.com/callback"],
            ),
        ],
    )

    with pytest.raises(AuthProductionConfigError, match="google_token_endpoint"):
        config.validate_production_safety(exec_env="production")
