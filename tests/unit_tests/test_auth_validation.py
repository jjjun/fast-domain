"""Unit tests for the structured auth config validators in ``auth/validation.py``.

Grouped by ``ConfigIssue.category``, mirroring the category list in
``collect_auth_config_issues``. Each test asserts both the category and the
(unchanged) message wording carried over from the old
``AuthConfig.validate_production_safety`` monolith.
"""

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from fast_domain.auth.config import (
    AuthConfig,
    AuthProductionConfigError,
    GoogleSignupProfile,
    TenantMount,
)
from fast_domain.auth.validation import collect_auth_config_issues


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


def _assert_issue(config, exec_env, category, message_fragments):
    issues = collect_auth_config_issues(config, exec_env=exec_env)
    messages = [issue.message for issue in issues if issue.category == category]

    assert messages, f"Expected a {category!r} issue for {exec_env!r}"
    for fragment in message_fragments:
        assert any(fragment in message for message in messages), fragment


def _private_key_as_public_config(rsa_key_pair):
    private_key, _public_key = rsa_key_pair
    return AuthConfig(
        enable=True,
        algorithm="RS256",
        private_key=private_key,
        public_key=private_key,
        secret_key="reset-token-hmac-secret",
        enable_cookie=False,
        allow_user_registration=False,
    )


def _mismatched_key_pair_config(rsa_key_pair):
    private_key, _public_key = rsa_key_pair
    _other_private_key, other_public_key = _generate_rsa_key_pair()
    return AuthConfig(
        enable=True,
        algorithm="RS256",
        private_key=private_key,
        public_key=other_public_key,
        secret_key="reset-token-hmac-secret",
        enable_cookie=False,
        allow_user_registration=False,
    )


ISSUE_CASES = [
    pytest.param(
        AuthConfig(enable=True, secret_key=None),
        "prod",
        "secret",
        ("secret_key",),
        id="production-requires-secret",
    ),
    pytest.param(
        AuthConfig(enable=True),
        "test",
        "secret",
        ("secret_key",),
        id="every-environment-requires-secret",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            algorithm="RS256",
            private_key="private-key",
            public_key="public-key",
            enable_cookie=False,
            allow_user_registration=False,
        ),
        "dev",
        "secret",
        ("secret_key", "CSRF", "manager base class"),
        id="rs256-requires-token-secret",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            algorithm="RS256",
            private_key="private-key",
            public_key="public-key",
            secret_key="CHANGE_THIS_SECRET_KEY",
            enable_cookie=False,
            allow_user_registration=False,
        ),
        "production",
        "secret",
        ("secret_key",),
        id="rs256-rejects-default-token-secret",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            algorithm="RS256",
            enable_cookie=False,
            allow_user_registration=False,
        ),
        "production",
        "keys",
        ("private_key", "public_key"),
        id="production-rs256-requires-key-pair",
    ),
    pytest.param(
        _private_key_as_public_config,
        "production",
        "keys",
        ("public_key contains private key material", "rotate both keys"),
        id="rs256-rejects-private-key-as-public-key",
    ),
    pytest.param(
        _mismatched_key_pair_config,
        "production",
        "keys",
        ("public_key does not match config.auth.private_key",),
        id="rs256-rejects-mismatched-key-pair",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            enable_bearer=False,
            enable_cookie=False,
        ),
        "development",
        "transport",
        ("transport",),
        id="requires-an-auth-transport",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            rate_limit_store="redis",
        ),
        "test",
        "rate_limit",
        ("rate_limit_redis_url",),
        id="redis-rate-limit-requires-url",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            rate_limit_store="external",
        ),
        "test",
        "rate_limit",
        ("must be either 'memory' or 'redis'",),
        id="rejects-unknown-rate-limit-store",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="prod-secret",
            enable_cookie=True,
            cookie_secure=False,
            allow_user_registration=False,
        ),
        "production",
        "cookie",
        ("cookie_secure",),
        id="production-cookie-auth-requires-secure-cookie",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            enable_cookie=True,
            cookie_samesite="none",
            cookie_secure=False,
        ),
        "dev",
        "cookie",
        ("cookie_secure", "cookie_samesite='none'"),
        id="samesite-none-requires-secure-cookie",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="prod-secret",
            enable_cookie=False,
            allow_user_registration=True,
        ),
        "prod",
        "registration",
        ("allow_user_registration_in_production",),
        id="production-public-registration-requires-opt-in",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            tenant_mounts=[
                TenantMount(tenant="a", base_path="/a/auth", allow_user_registration=True),
            ],
        ),
        "production",
        "registration",
        ("allow_user_registration_in_production",),
        id="tenant-registration-requires-production-opt-in",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            default_user_role="admin",
            allow_user_registration=True,
            allow_user_registration_in_production=True,
        ),
        "production",
        "registration",
        ("admin-equivalent",),
        id="registration-rejects-admin-default-role",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            default_user_role="admin",
            allow_user_registration=True,
        ),
        "development",
        "registration",
        ("admin-equivalent",),
        id="admin-default-role-check-applies-outside-production",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            tenant_mounts=[
                TenantMount(
                    tenant="a",
                    base_path="/a/auth",
                    default_user_role="admin",
                    allow_user_registration=True,
                    allow_user_registration_in_production=True,
                ),
            ],
        ),
        "production",
        "registration",
        ("admin-equivalent",),
        id="tenant-registration-rejects-admin-default-role",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            allow_password_login=False,
            allow_user_registration=True,
        ),
        "development",
        "registration",
        ("allow_password_login=False", "tenant='default'"),
        id="default-mount-rejects-registration-without-password-login",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            tenant_mounts=[
                TenantMount(
                    tenant="a",
                    base_path="/a/auth",
                    allow_password_login=False,
                    allow_user_registration=True,
                ),
            ],
        ),
        "development",
        "registration",
        ("allow_password_login=False", "tenant='a'"),
        id="tenant-mount-rejects-registration-without-password-login",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            allow_self_deletion=True,
            access_token_include_iat=False,
        ),
        "development",
        "self_deletion",
        ("access_token_include_iat=True", "tenant='default'"),
        id="default-mount-self-deletion-requires-token-iat",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            access_token_include_iat=False,
            tenant_mounts=[
                TenantMount(tenant="a", base_path="/a/auth", allow_self_deletion=True),
            ],
        ),
        "development",
        "self_deletion",
        ("access_token_include_iat=True", "tenant='a'"),
        id="tenant-mount-self-deletion-requires-token-iat",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            self_deletion_max_token_age_seconds=0,
        ),
        "development",
        "self_deletion",
        ("config.auth.self_deletion_max_token_age_seconds", "positive integer"),
        id="default-mount-rejects-non-positive-self-deletion-token-age",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            tenant_mounts=[
                TenantMount(
                    tenant="a",
                    base_path="/a/auth",
                    self_deletion_max_token_age_seconds=-1,
                ),
            ],
        ),
        "development",
        "self_deletion",
        ("TenantMount.self_deletion_max_token_age_seconds", "tenant='a'"),
        id="tenant-mount-rejects-non-positive-self-deletion-token-age",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            default_user_role="admin",
            allow_user_registration=True,
            tenant_mounts=[TenantMount(tenant="   ", base_path="/a/auth")],
        ),
        "production",
        "registration",
        ("admin-equivalent",),
        id="admin-role-check-survives-blank-mount-name",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            google_client_id="client-id",
            google_jwks_url="http://example.com/jwks",
            google_signup_profiles=[
                GoogleSignupProfile(path="/product/auth/google", allow_signup=False),
            ],
        ),
        "test",
        "google",
        ("google_jwks_url",),
        id="google-sign-in-requires-https-jwks-url",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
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
        ),
        "production",
        "google",
        ("google_token_endpoint",),
        id="google-code-sign-in-requires-https-token-endpoint",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            google_client_id="client-id",
            google_signup_profiles=[GoogleSignupProfile(path="", allow_signup=False)],
        ),
        "test",
        "google_profiles",
        ("absolute paths",),
        id="google-profile-rejects-empty-path",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            google_client_id="client-id",
            google_signup_profiles=[
                GoogleSignupProfile(path="auth/google", allow_signup=False),
            ],
        ),
        "test",
        "google_profiles",
        ("absolute paths",),
        id="google-profile-rejects-relative-path",
    ),
    pytest.param(
        AuthConfig(
            google_client_id="client-id",
            google_signup_profiles=[
                GoogleSignupProfile(path="/product/auth/google", allow_signup=False),
            ],
        ),
        "test",
        "google_profiles",
        ("auth.enable",),
        id="google-profile-requires-auth-enabled",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            google_signup_profiles=[
                GoogleSignupProfile(path="/product/auth/google", allow_signup=False),
            ],
        ),
        "test",
        "google_profiles",
        ("effective client_id",),
        id="google-profile-requires-effective-client-id",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            google_client_id="client-id",
            google_signup_profiles=[
                GoogleSignupProfile(path="/product/auth/google", allow_signup=False),
                GoogleSignupProfile(path="/product/auth/google", allow_signup=False),
            ],
        ),
        "test",
        "google_profiles",
        ("paths must be unique",),
        id="google-profile-paths-must-be-unique",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            google_client_id="client-id",
            google_signup_profiles=[
                GoogleSignupProfile(
                    path="/product/auth/google",
                    allow_signup=False,
                    client_secret="profile-client-secret",
                ),
            ],
        ),
        "production",
        "google_profiles",
        ("allowed_redirect_uris",),
        id="production-code-profile-requires-redirect-uris",
    ),
    pytest.param(
        AuthConfig(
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
        ),
        "test",
        "google_profiles",
        ("admin-equivalent",),
        id="google-profile-rejects-admin-signup-role",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            google_client_id="client-id",
            google_signup_profiles=[
                GoogleSignupProfile(path="/product/auth/google", allow_signup=True),
            ],
        ),
        "production",
        "google_profiles",
        ("requires allow_signup_in_production=True",),
        id="production-google-signup-requires-opt-in",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            google_client_id="client-id",
            tenant_mounts=[TenantMount(tenant="a", base_path="/a/auth")],
            google_signup_profiles=[
                GoogleSignupProfile(
                    path="/product/auth/google",
                    allow_signup=False,
                    tenant="unknown-tenant",
                ),
            ],
        ),
        "test",
        "google_profiles",
        ("tenant_mounts entry",),
        id="google-profile-rejects-unknown-tenant",
    ),
    pytest.param(
        AuthConfig(enable=True, secret_key="test-secret", tenant="   "),
        "test",
        "tenant",
        ("tenant",),
        id="auth-rejects-blank-tenant",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            tenant_mounts=[TenantMount(tenant="default", base_path="/a/auth")],
        ),
        "test",
        "tenant_mounts",
        ("tenant names must be unique",),
        id="tenant-mount-rejects-default-tenant-name",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            tenant_mounts=[
                TenantMount(tenant="a", base_path="/a/auth"),
                TenantMount(tenant="a", base_path="/a2/auth"),
            ],
        ),
        "test",
        "tenant_mounts",
        ("tenant names must be unique",),
        id="tenant-mounts-reject-duplicate-names",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            base_path="/auth",
            tenant_mounts=[TenantMount(tenant="a", base_path="/auth/sub")],
        ),
        "test",
        "tenant_mounts",
        ("a prefix of another",),
        id="tenant-mounts-reject-overlapping-paths",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            access_token_audience="shared-audience",
            tenant_mounts=[
                TenantMount(tenant="a", base_path="/a/auth", audience="shared-audience"),
            ],
        ),
        "test",
        "tenant_mounts",
        ("pairwise disjoint",),
        id="tenant-mounts-reject-shared-audience",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            cookie_name="shared_cookie",
            tenant_mounts=[
                TenantMount(tenant="a", base_path="/a/auth", cookie_name="shared_cookie"),
            ],
        ),
        "test",
        "tenant_mounts",
        ("cookie_name values must be unique",),
        id="tenant-mounts-reject-duplicate-cookie-name",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            csrf_cookie_name="shared_csrf",
            tenant_mounts=[
                TenantMount(tenant="a", base_path="/a/auth", csrf_cookie_name="shared_csrf"),
            ],
        ),
        "test",
        "tenant_mounts",
        ("csrf_cookie_name values must be unique",),
        id="tenant-mounts-reject-duplicate-csrf-cookie-name",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            tenant_mounts=[
                TenantMount(tenant="b", base_path="/b/auth", csrf_cookie_name="access_token"),
            ],
        ),
        "test",
        "tenant_mounts",
        ("cookie_name and csrf_cookie_name",),
        id="tenant-mounts-reject-cross-mount-cookie-collision",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret",
            tenant_mounts=[
                TenantMount(
                    tenant="c",
                    base_path="/c/auth",
                    cookie_name="c_tok",
                    csrf_cookie_name="c_tok",
                ),
            ],
        ),
        "test",
        "tenant_mounts",
        ("cookie_name and csrf_cookie_name",),
        id="tenant-mount-rejects-own-cookie-collision",
    ),
]

NO_ISSUE_CASES = [
    pytest.param(
        lambda rsa_key_pair: AuthConfig(
            enable=True,
            algorithm="RS256",
            private_key=rsa_key_pair[0],
            public_key=rsa_key_pair[1],
            secret_key="reset-token-hmac-secret",
            enable_cookie=False,
            allow_user_registration=False,
        ),
        "production",
        id="production-rs256-valid-key-pair-and-secret",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret-that-is-at-least-32-bytes",
            enable_cookie=True,
            cookie_samesite="none",
            cookie_secure=True,
        ),
        "dev",
        id="samesite-none-with-secure-cookie",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret-that-is-at-least-32-bytes",
            enable_cookie=True,
            cookie_secure=True,
            allow_user_registration=True,
            allow_user_registration_in_production=True,
        ),
        "prod",
        id="production-public-registration-opted-in",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret-that-is-at-least-32-bytes",
            tenant_mounts=[
                TenantMount(
                    tenant="a",
                    base_path="/a/auth",
                    allow_user_registration=True,
                    allow_user_registration_in_production=True,
                ),
            ],
        ),
        "production",
        id="tenant-registration-opted-in",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret-that-is-at-least-32-bytes",
            allow_password_login=False,
            tenant_mounts=[
                TenantMount(tenant="a", base_path="/a/auth", allow_password_login=False),
                TenantMount(
                    tenant="b",
                    base_path="/b/auth",
                    allow_user_registration=True,
                    allow_user_registration_in_production=True,
                ),
            ],
        ),
        "production",
        id="password-login-disabled-without-registration",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret-that-is-at-least-32-bytes",
            allow_self_deletion=True,
            self_deletion_max_token_age_seconds=300,
            tenant_mounts=[
                TenantMount(
                    tenant="a",
                    base_path="/a/auth",
                    allow_self_deletion=True,
                    self_deletion_max_token_age_seconds=60,
                ),
            ],
        ),
        "production",
        id="self-deletion-with-token-iat-and-positive-age",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret-that-is-at-least-32-bytes",
            access_token_include_iat=False,
        ),
        "production",
        id="token-iat-disabled-without-self-deletion",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret-that-is-at-least-32-bytes",
            default_user_role="user",
            allow_user_registration=True,
            allow_user_registration_in_production=True,
        ),
        "production",
        id="registration-with-non-admin-role",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret-that-is-at-least-32-bytes",
            default_user_role="admin",
            allow_user_registration=False,
        ),
        "production",
        id="registration-disabled-skips-admin-role-check",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret-that-is-at-least-32-bytes",
            google_client_id="global-client-id",
            google_signup_profiles=[
                GoogleSignupProfile(path="/product/auth/google", allow_signup=False),
            ],
        ),
        "test",
        id="google-profile-uses-global-client-id",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret-that-is-at-least-32-bytes",
            google_signup_profiles=[
                GoogleSignupProfile(
                    path="/product/auth/google",
                    allow_signup=False,
                    client_id="profile-client-id",
                ),
            ],
        ),
        "test",
        id="google-profile-client-id-override",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret-that-is-at-least-32-bytes",
            google_client_id="client-id",
            google_signup_profiles=[
                GoogleSignupProfile(path="/auth/google/id-token", allow_signup=False),
            ],
        ),
        "test",
        id="google-profile-former-legacy-path",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret-that-is-at-least-32-bytes",
            google_client_id="client-id",
            google_signup_profiles=[
                GoogleSignupProfile(
                    path="/product/auth/google",
                    allow_signup=True,
                    allow_signup_in_production=True,
                ),
            ],
        ),
        "production",
        id="production-google-signup-opted-in",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret-that-is-at-least-32-bytes",
            google_client_id="client-id",
            tenant_mounts=[TenantMount(tenant="a", base_path="/a/auth")],
            google_signup_profiles=[
                GoogleSignupProfile(
                    path="/product/auth/google",
                    allow_signup=False,
                    tenant="a",
                ),
            ],
        ),
        "test",
        id="google-profile-configured-tenant",
    ),
    pytest.param(
        AuthConfig(
            enable=True,
            secret_key="test-secret-that-is-at-least-32-bytes",
            tenant_mounts=[
                TenantMount(tenant="a", base_path="/a/auth"),
                TenantMount(tenant="b", base_path="/b/auth"),
            ],
        ),
        "test",
        id="isolated-tenant-mount-configuration",
    ),
]


@pytest.mark.parametrize(
    ("config", "exec_env", "category", "message_fragments"),
    ISSUE_CASES,
)
def test_auth_config_issues(
    config,
    exec_env,
    category,
    message_fragments,
    rsa_key_pair,
):
    if callable(config):
        config = config(rsa_key_pair)

    _assert_issue(config, exec_env, category, message_fragments)


@pytest.mark.parametrize(("config", "exec_env"), NO_ISSUE_CASES)
def test_valid_auth_configs_have_no_issues(config, exec_env, rsa_key_pair):
    if callable(config):
        config = config(rsa_key_pair)

    assert collect_auth_config_issues(config, exec_env=exec_env) == []


def test_google_signup_profile_tenant_none_means_default_tenant():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret-that-is-at-least-32-bytes",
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


def test_tenant_mount_google_profile_path_must_be_unique():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret-that-is-at-least-32-bytes",
        google_client_id="client-id",
        google_signup_profiles=[
            GoogleSignupProfile(path="/a/auth/google", allow_signup=False),
        ],
        tenant_mounts=[
            TenantMount(
                tenant="a",
                base_path="/a/auth",
                google=GoogleSignupProfile(allow_signup=False),
            ),
        ],
    )

    issues = collect_auth_config_issues(config, exec_env="test")

    assert any(
        "paths must be unique: /a/auth/google" in issue.message
        for issue in issues
    )


def test_tenant_mount_google_profile_tenant_must_match_mount():
    config = AuthConfig(
        enable=True,
        secret_key="test-secret-that-is-at-least-32-bytes",
        google_client_id="client-id",
        tenant_mounts=[
            TenantMount(
                tenant="a",
                base_path="/a/auth",
                google=GoogleSignupProfile(
                    path="/custom/google",
                    allow_signup=False,
                    tenant="b",
                ),
            ),
        ],
    )

    issues = collect_auth_config_issues(config, exec_env="test")

    assert any(
        "TenantMount.google tenant must match its mount tenant" in issue.message
        for issue in issues
    )


@pytest.mark.parametrize(
    ("exec_env", "expected"),
    [("production", True), ("test", False)],
)
def test_cookie_auth_rejects_disabled_csrf_only_in_production(exec_env, expected):
    config = AuthConfig(
        enable=True,
        secret_key="a-production-test-secret-that-is-long-enough",
        enable_cookie=True,
        cookie_secure=True,
        csrf_enabled=False,
    )

    codes = {issue.code for issue in collect_auth_config_issues(config, exec_env=exec_env)}

    assert ("csrf_disabled_with_cookie_auth" in codes) is expected


@pytest.mark.parametrize("secret_key", ["   ", "short"])
@pytest.mark.parametrize("exec_env", ["production", "test"])
def test_hs_secret_key_rejects_blank_and_short_values(secret_key, exec_env):
    config = AuthConfig(enable=True, secret_key=secret_key)

    codes = {issue.code for issue in collect_auth_config_issues(config, exec_env=exec_env)}

    if secret_key.isspace():
        assert "secret_key_required" in codes
    else:
        assert "secret_key_too_short" in codes


@pytest.mark.parametrize(
    "config",
    [
        AuthConfig(
            enable=True,
            secret_key="a-production-test-secret-that-is-long-enough",
            access_token_audience=[],
        ),
        AuthConfig(
            enable=True,
            secret_key="a-production-test-secret-that-is-long-enough",
            tenant_mounts=[TenantMount(tenant="a", base_path="/a/auth", audience=[])],
        ),
    ],
    ids=["default-mount", "tenant-mount"],
)
def test_empty_effective_access_token_audience_is_reported_for_every_mount(config):
    issues = collect_auth_config_issues(config, exec_env="test")

    assert "access_token_audience_empty" in {issue.code for issue in issues}


@pytest.mark.parametrize(
    ("exec_env", "expected"),
    [("production", True), ("test", False)],
)
def test_cookie_auth_rejects_disabled_httponly_only_in_production(exec_env, expected):
    config = AuthConfig(
        enable=True,
        secret_key="a-production-test-secret-that-is-long-enough",
        enable_cookie=True,
        cookie_secure=True,
        cookie_httponly=False,
    )

    codes = {issue.code for issue in collect_auth_config_issues(config, exec_env=exec_env)}

    assert ("cookie_httponly_disabled_in_production" in codes) is expected


def test_valid_hs_secret_key_has_no_secret_validation_issue():
    config = AuthConfig(
        enable=True,
        secret_key="a-production-test-secret-that-is-long-enough",
    )

    codes = {issue.code for issue in collect_auth_config_issues(config, exec_env="test")}

    assert "secret_key_required" not in codes
    assert "secret_key_too_short" not in codes
