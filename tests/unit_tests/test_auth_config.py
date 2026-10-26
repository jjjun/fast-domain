"""Unit tests for authentication configuration (non-validator behavior).

Tests for ``AuthConfig.validate_production_safety`` / ``collect_auth_config_issues``
live in ``test_auth_validation.py``, grouped by validator category.
"""

import pytest

from fast_domain.auth.config import (
    AuthConfig,
    AuthProductionConfigError,
    GoogleSignupProfile,
    TenantMount,
)


def test_auth_default_tenant_is_default():
    config = AuthConfig()

    assert config.tenant == "default"


def test_google_profile_security_requirements_fall_back_to_auth_config():
    auth = AuthConfig(google_require_nonce=True, google_require_pkce=True)
    profile = GoogleSignupProfile(path="/auth/google", allow_signup=False)

    assert profile.effective_require_nonce(auth) is True
    assert profile.effective_require_pkce(auth) is True

    profile.require_nonce = False
    profile.require_pkce = False
    assert profile.effective_require_nonce(auth) is False
    assert profile.effective_require_pkce(auth) is False


def test_login_rate_limit_is_enabled_by_default():
    config = AuthConfig(enable=True)

    assert config.login_rate_limit_enabled is True
    assert config.rate_limit_store == "memory"
    assert config.login_rate_limit_window_seconds == 300
    assert config.login_rate_limit_max_failed_by_email == 10
    assert config.login_rate_limit_max_failed_by_ip == 50
    assert config.login_rate_limit_max_failed_by_email_ip == 5
    assert config.rate_limit_redis_url is None
    assert config.login_rate_limit_trust_forwarded_for is False
    assert config.registration_rate_limit_enabled is False
    assert config.registration_rate_limit_limit == 5
    assert config.registration_rate_limit_window_seconds == 3600


def test_csrf_protection_is_enabled_by_default_for_cookie_auth():
    config = AuthConfig()

    assert config.csrf_enabled is True
    assert config.csrf_cookie_name == "csrf_token"
    assert config.csrf_trusted_origins == []
    assert config.csrf_token_ttl_seconds == 900
    assert config.csrf_trust_forwarded_origin is False


def test_default_admin_password_is_rejected_in_every_environment():
    config = AuthConfig()

    with pytest.raises(AuthProductionConfigError, match="default admin password"):
        config.validate_admin_password_for_environment(
            password="admin123",
            exec_env="development",
        )


def test_tenant_mount_effective_defaults_derive_from_tenant():
    mount = TenantMount(tenant="a", base_path="/a/auth")

    assert mount.effective_audience() == "fast-domain:a"
    assert mount.effective_cookie_name() == "a_access_token"
    assert mount.effective_csrf_cookie_name() == "a_csrf_token"


def test_tenant_mount_effective_values_can_be_overridden():
    mount = TenantMount(
        tenant="a",
        base_path="/a/auth",
        audience="custom-audience",
        cookie_name="custom_cookie",
        csrf_cookie_name="custom_csrf",
        default_user_role="editor",
    )
    auth = AuthConfig(default_user_role="user")

    assert mount.effective_audience() == "custom-audience"
    assert mount.effective_cookie_name() == "custom_cookie"
    assert mount.effective_csrf_cookie_name() == "custom_csrf"
    assert mount.effective_default_user_role(auth) == "editor"


def test_tenant_mount_default_user_role_falls_back_to_auth():
    mount = TenantMount(tenant="a", base_path="/a/auth")
    auth = AuthConfig(default_user_role="visitor")

    assert mount.effective_default_user_role(auth) == "visitor"


def test_tenant_mount_google_profile_uses_mount_defaults_and_merges_global_profiles():
    global_profile = GoogleSignupProfile(path="/auth/google", allow_signup=False)
    auth = AuthConfig(
        default_user_role="visitor",
        google_signup_profiles=[global_profile],
        tenant_mounts=[
            TenantMount(
                tenant="a",
                base_path="/a/auth",
                default_user_role="editor",
                google=GoogleSignupProfile(allow_signup=True),
            ),
        ],
    )

    profiles = auth.resolve_google_signup_profiles()

    assert profiles[0] is global_profile
    assert [(profile.path, profile.tenant, profile.signup_role) for profile in profiles] == [
        ("/auth/google", None, None),
        ("/a/auth/google", "a", "editor"),
    ]


def test_resolve_all_mounts_returns_default_then_tenant_mounts():
    config = AuthConfig(
        tenant="default",
        base_path="/auth",
        tenant_mounts=[
            TenantMount(tenant="a", base_path="/a/auth"),
            TenantMount(tenant="b", base_path="/b/auth"),
        ],
    )

    resolved = config.resolve_all_mounts()

    assert [mount.tenant for mount in resolved] == ["default", "a", "b"]
    assert [mount.base_path for mount in resolved] == ["/auth", "/a/auth", "/b/auth"]


def test_resolve_mount_returns_default_for_none_and_default_tenant_name():
    config = AuthConfig(tenant="default", base_path="/auth")

    assert config.resolve_mount(None).base_path == "/auth"
    assert config.resolve_mount("default").base_path == "/auth"


def test_resolve_mount_returns_configured_tenant_mount():
    config = AuthConfig(
        tenant_mounts=[TenantMount(tenant="a", base_path="/a/auth")],
    )

    resolved = config.resolve_mount("a")

    assert resolved.tenant == "a"
    assert resolved.base_path == "/a/auth"


def test_resolve_mount_rejects_unknown_tenant():
    config = AuthConfig()

    with pytest.raises(ValueError, match="Unknown auth tenant mount"):
        config.resolve_mount("does-not-exist")


def test_resolve_mount_for_path_matches_longest_prefix():
    config = AuthConfig(
        tenant="default",
        base_path="/auth",
        tenant_mounts=[TenantMount(tenant="a", base_path="/a/auth")],
    )

    assert config.resolve_mount_for_path("/a/auth/login").tenant == "a"
    assert config.resolve_mount_for_path("/auth/login").tenant == "default"
    assert config.resolve_mount_for_path("/unrelated/path") is None


def test_self_deletion_max_token_age_defaults_to_ten_minutes():
    assert AuthConfig().self_deletion_max_token_age_seconds == 600
    assert AuthConfig().resolve_mount(None).self_deletion_max_token_age_seconds == 600


def test_tenant_mount_self_deletion_max_token_age_inherits_or_overrides():
    config = AuthConfig(
        self_deletion_max_token_age_seconds=900,
        tenant_mounts=[
            TenantMount(tenant="inherit", base_path="/inherit/auth"),
            TenantMount(
                tenant="override",
                base_path="/override/auth",
                self_deletion_max_token_age_seconds=60,
            ),
        ],
    )

    assert config.resolve_mount(None).self_deletion_max_token_age_seconds == 900
    assert config.resolve_mount("inherit").self_deletion_max_token_age_seconds == 900
    assert config.resolve_mount("override").self_deletion_max_token_age_seconds == 60


def test_find_tenant_mount_normalizes_lookup():
    config = AuthConfig(tenant_mounts=[TenantMount(tenant="a", base_path="/a/auth")])

    assert config.find_tenant_mount(" a ") is not None
    assert config.find_tenant_mount("b") is None


def test_get_runtime_secret_key_raises_when_secret_key_is_none():
    config = AuthConfig(secret_key=None)

    with pytest.raises(AuthProductionConfigError, match="secret_key must be set"):
        config.get_runtime_secret_key(exec_env="development")
