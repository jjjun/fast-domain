"""Unit tests for the structured auth config validators in ``auth/validation.py``.

Grouped by ``ConfigIssue.category``, mirroring the category list in
``collect_auth_config_issues``. Each test asserts both the category and the
(unchanged) message wording carried over from the old
``AuthConfig.validate_production_safety`` monolith.
"""

import pytest

from fast_domain.auth.config import (
    AuthConfig,
    AuthProductionConfigError,
    GoogleSignupProfile,
    TenantMount,
)
from fast_domain.auth.validation import collect_auth_config_issues


def _messages(issues, category):
    return [issue.message for issue in issues if issue.category == category]


# --- validate_production_safety() thin wrapper ---


def test_validate_production_safety_wrapper_raises_with_issues_and_joined_message():
    config = AuthConfig(enable=True, secret_key=None)

    with pytest.raises(AuthProductionConfigError) as exc_info:
        config.validate_production_safety(exec_env="prod")

    assert str(exc_info.value) == (
        "config.auth.secret_key must be set and must not use CHANGE_THIS_SECRET_KEY"
    )
    assert [issue.category for issue in exc_info.value.issues] == ["secret"]
    assert exc_info.value.issues[0].message == str(exc_info.value)


# --- secret ---


def test_production_auth_requires_secret_key():
    config = AuthConfig(enable=True, secret_key=None)

    issues = collect_auth_config_issues(config, exec_env="prod")

    assert any("secret_key" in message for message in _messages(issues, "secret"))


def test_auth_requires_secret_key_in_every_environment():
    config = AuthConfig(enable=True)

    issues = collect_auth_config_issues(config, exec_env="test")

    assert any("secret_key" in message for message in _messages(issues, "secret"))


def test_rs_algorithm_requires_token_secret_in_every_environment():
    config = AuthConfig(
        enable=True,
        algorithm="RS256",
        private_key="private-key",
        public_key="public-key",
        enable_cookie=False,
        allow_user_registration=False,
    )

    issues = collect_auth_config_issues(config, exec_env="dev")

    messages = _messages(issues, "secret")
    assert any("secret_key" in message and "password-reset and verification tokens" in message for message in messages)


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

    issues = collect_auth_config_issues(config, exec_env="production")

    assert any("secret_key" in message for message in _messages(issues, "secret"))


# --- keys ---


def test_production_rs_algorithm_requires_key_pair():
    config = AuthConfig(
        enable=True,
        algorithm="RS256",
        enable_cookie=False,
        allow_user_registration=False,
    )

    issues = collect_auth_config_issues(config, exec_env="production")

    assert any("private_key" in message for message in _messages(issues, "keys"))
    assert any("public_key" in message for message in _messages(issues, "keys"))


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

    assert collect_auth_config_issues(config, exec_env="production") == []


# --- transport ---


def test_auth_requires_at_least_one_transport():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        enable_bearer=False,
        enable_cookie=False,
    )

    issues = collect_auth_config_issues(config, exec_env="development")

    assert any("transport" in message for message in _messages(issues, "transport"))


# --- cookie ---


def test_production_cookie_auth_requires_secure_cookie():
    config = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        enable_cookie=True,
        cookie_secure=False,
        allow_user_registration=False,
    )

    issues = collect_auth_config_issues(config, exec_env="production")

    assert any("cookie_secure" in message for message in _messages(issues, "cookie"))


def test_samesite_none_requires_secure_even_outside_production():
    config = AuthConfig(
        enable=True,
        enable_cookie=True,
        cookie_samesite="none",
        cookie_secure=False,
    )

    issues = collect_auth_config_issues(config, exec_env="dev")

    messages = _messages(issues, "cookie")
    assert any("cookie_secure" in message and "cookie_samesite='none'" in message for message in messages)


def test_samesite_none_allows_secure_cookie():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        enable_cookie=True,
        cookie_samesite="none",
        cookie_secure=True,
    )

    assert collect_auth_config_issues(config, exec_env="dev") == []


# --- registration ---


def test_production_public_registration_requires_explicit_opt_in():
    config = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        enable_cookie=False,
        allow_user_registration=True,
    )

    issues = collect_auth_config_issues(config, exec_env="prod")

    assert any(
        "allow_user_registration_in_production" in message
        for message in _messages(issues, "registration")
    )


def test_production_public_registration_can_be_explicitly_enabled():
    config = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        enable_cookie=True,
        cookie_secure=True,
        allow_user_registration=True,
        allow_user_registration_in_production=True,
    )

    assert collect_auth_config_issues(config, exec_env="prod") == []


def test_tenant_mount_registration_requires_production_opt_in():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        tenant_mounts=[
            TenantMount(tenant="a", base_path="/a/auth", allow_user_registration=True),
        ],
    )

    issues = collect_auth_config_issues(config, exec_env="production")

    assert any(
        "allow_user_registration_in_production" in message
        for message in _messages(issues, "registration")
    )


def test_tenant_mount_registration_production_opt_in_is_accepted():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        tenant_mounts=[
            TenantMount(
                tenant="a",
                base_path="/a/auth",
                allow_user_registration=True,
                allow_user_registration_in_production=True,
            ),
        ],
    )

    assert collect_auth_config_issues(config, exec_env="production") == []


# --- google (legacy Google route settings) ---


@pytest.mark.parametrize("exec_env", ["test", "development", "production"])
def test_google_sign_in_requires_client_id_in_every_environment(exec_env):
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_enable=True,
    )

    issues = collect_auth_config_issues(config, exec_env=exec_env)

    assert any("google_client_id" in message for message in _messages(issues, "google"))


def test_google_sign_in_requires_https_jwks_url():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_enable=True,
        google_client_id="client-id",
        google_jwks_url="http://example.com/jwks",
    )

    issues = collect_auth_config_issues(config, exec_env="test")

    assert any("google_jwks_url" in message for message in _messages(issues, "google"))


def test_google_sign_in_requires_auth_to_be_enabled():
    config = AuthConfig(
        enable=False,
        google_enable=True,
        google_client_id="client-id",
    )

    issues = collect_auth_config_issues(config, exec_env="test")

    assert any("auth.enable" in message for message in _messages(issues, "google"))


def test_google_signup_requires_google_sign_in_to_be_enabled():
    config = AuthConfig(
        google_allow_signup=True,
    )

    issues = collect_auth_config_issues(config, exec_env="test")

    assert any("google_enable" in message for message in _messages(issues, "google"))


def test_google_signup_rejects_admin_equivalent_role():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_enable=True,
        google_client_id="client-id",
        google_allow_signup=True,
        google_signup_role="admin",
    )

    issues = collect_auth_config_issues(config, exec_env="test")

    assert any("admin-equivalent" in message for message in _messages(issues, "google"))


def test_google_signup_requires_explicit_production_opt_in():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_enable=True,
        google_client_id="client-id",
        google_allow_signup=True,
    )

    issues = collect_auth_config_issues(config, exec_env="production")

    assert any(
        "google_allow_signup_in_production" in message for message in _messages(issues, "google")
    )


def test_google_signup_production_opt_in_is_accepted():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_enable=True,
        google_client_id="client-id",
        google_allow_signup=True,
        google_allow_signup_in_production=True,
    )

    assert collect_auth_config_issues(config, exec_env="production") == []


def test_google_code_sign_in_requires_redirect_uris_in_production():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_enable=True,
        google_client_id="client-id",
        google_client_secret="client-secret",
    )

    issues = collect_auth_config_issues(config, exec_env="production")

    assert any("allowed_redirect_uris" in message for message in _messages(issues, "google"))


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

    issues = collect_auth_config_issues(config, exec_env="production")

    assert any("google_token_endpoint" in message for message in _messages(issues, "google"))


# --- google_profiles ---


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

    issues = collect_auth_config_issues(config, exec_env="test")

    assert any("absolute paths" in message for message in _messages(issues, "google_profiles"))


def test_google_signup_profile_requires_auth_to_be_enabled():
    config = AuthConfig(
        google_client_id="client-id",
        google_signup_profiles=[
            GoogleSignupProfile(path="/product/auth/google", allow_signup=False),
        ],
    )

    issues = collect_auth_config_issues(config, exec_env="test")

    assert any("auth.enable" in message for message in _messages(issues, "google_profiles"))


def test_google_signup_profile_uses_global_client_id_fallback():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_client_id="global-client-id",
        google_signup_profiles=[
            GoogleSignupProfile(path="/product/auth/google", allow_signup=False),
        ],
    )

    assert collect_auth_config_issues(config, exec_env="test") == []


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

    assert collect_auth_config_issues(config, exec_env="test") == []


def test_google_signup_profile_requires_effective_client_id():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_signup_profiles=[
            GoogleSignupProfile(path="/product/auth/google", allow_signup=False),
        ],
    )

    issues = collect_auth_config_issues(config, exec_env="test")

    assert any(
        "effective client_id" in message for message in _messages(issues, "google_profiles")
    )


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

    issues = collect_auth_config_issues(config, exec_env="test")

    assert any(
        "paths must be unique" in message for message in _messages(issues, "google_profiles")
    )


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

    issues = collect_auth_config_issues(config, exec_env="test")

    assert any("collides" in message for message in _messages(issues, "google_profiles"))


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

    issues = collect_auth_config_issues(config, exec_env="test")

    assert any("admin-equivalent" in message for message in _messages(issues, "google_profiles"))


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

    issues = collect_auth_config_issues(config, exec_env="test")

    assert any("sign_in_roles" in message for message in _messages(issues, "google_profiles"))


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

    assert collect_auth_config_issues(config, exec_env="test") == []


def test_google_signup_profile_requires_explicit_production_opt_in():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_client_id="client-id",
        google_signup_profiles=[
            GoogleSignupProfile(path="/product/auth/google", allow_signup=True),
        ],
    )

    issues = collect_auth_config_issues(config, exec_env="production")

    assert any(
        "requires allow_signup_in_production=True" in message
        for message in _messages(issues, "google_profiles")
    )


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

    assert collect_auth_config_issues(config, exec_env="production") == []


def test_google_signup_profile_tenant_must_be_default_or_configured_mount():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_client_id="client-id",
        google_signup_profiles=[
            GoogleSignupProfile(
                path="/product/auth/google",
                allow_signup=False,
                tenant="unknown-tenant",
            ),
        ],
    )

    issues = collect_auth_config_issues(config, exec_env="test")

    assert any(
        "tenant_mounts entry" in message for message in _messages(issues, "google_profiles")
    )


def test_google_signup_profile_tenant_accepts_configured_tenant_mount():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_client_id="client-id",
        tenant_mounts=[TenantMount(tenant="a", base_path="/a/auth")],
        google_signup_profiles=[
            GoogleSignupProfile(
                path="/product/auth/google",
                allow_signup=False,
                tenant="a",
            ),
        ],
    )

    assert collect_auth_config_issues(config, exec_env="test") == []


def test_google_signup_profile_tenant_none_means_default_tenant():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        google_client_id="client-id",
        google_signup_profiles=[
            GoogleSignupProfile(
                path="/product/auth/google",
                allow_signup=False,
            ),
        ],
    )

    assert collect_auth_config_issues(config, exec_env="test") == []
    assert config.google_signup_profiles[0].effective_tenant(config) == "default"


# --- tenant ---


def test_auth_rejects_blank_tenant_in_every_environment():
    config = AuthConfig(enable=True, secret_key="test-secret", tenant="   ")

    issues = collect_auth_config_issues(config, exec_env="test")

    assert any("tenant" in message for message in _messages(issues, "tenant"))


# --- tenant_mounts ---


def test_tenant_mounts_reject_duplicate_tenant_names():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        tenant_mounts=[
            TenantMount(tenant="default", base_path="/a/auth"),
        ],
    )

    issues = collect_auth_config_issues(config, exec_env="test")

    assert any(
        "tenant names must be unique" in message for message in _messages(issues, "tenant_mounts")
    )


def test_tenant_mounts_reject_duplicate_tenant_names_between_two_mounts():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        tenant_mounts=[
            TenantMount(tenant="a", base_path="/a/auth"),
            TenantMount(tenant="a", base_path="/a2/auth"),
        ],
    )

    issues = collect_auth_config_issues(config, exec_env="test")

    assert any(
        "tenant names must be unique" in message for message in _messages(issues, "tenant_mounts")
    )


def test_tenant_mounts_reject_overlapping_base_path():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        base_path="/auth",
        tenant_mounts=[
            TenantMount(tenant="a", base_path="/auth/sub"),
        ],
    )

    issues = collect_auth_config_issues(config, exec_env="test")

    assert any(
        "a prefix of another" in message for message in _messages(issues, "tenant_mounts")
    )


def test_tenant_mounts_reject_shared_audience():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        access_token_audience="shared-audience",
        tenant_mounts=[
            TenantMount(tenant="a", base_path="/a/auth", audience="shared-audience"),
        ],
    )

    issues = collect_auth_config_issues(config, exec_env="test")

    assert any("pairwise disjoint" in message for message in _messages(issues, "tenant_mounts"))


def test_tenant_mounts_reject_duplicate_cookie_name():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        cookie_name="shared_cookie",
        tenant_mounts=[
            TenantMount(tenant="a", base_path="/a/auth", cookie_name="shared_cookie"),
        ],
    )

    issues = collect_auth_config_issues(config, exec_env="test")

    assert any(
        "cookie_name values must be unique" in message
        for message in _messages(issues, "tenant_mounts")
    )


def test_tenant_mounts_reject_duplicate_csrf_cookie_name():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        csrf_cookie_name="shared_csrf",
        tenant_mounts=[
            TenantMount(tenant="a", base_path="/a/auth", csrf_cookie_name="shared_csrf"),
        ],
    )

    issues = collect_auth_config_issues(config, exec_env="test")

    assert any(
        "csrf_cookie_name values must be unique" in message
        for message in _messages(issues, "tenant_mounts")
    )


def test_tenant_mounts_isolated_configuration_passes():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret",
        tenant_mounts=[
            TenantMount(tenant="a", base_path="/a/auth"),
            TenantMount(tenant="b", base_path="/b/auth"),
        ],
    )

    assert collect_auth_config_issues(config, exec_env="test") == []
