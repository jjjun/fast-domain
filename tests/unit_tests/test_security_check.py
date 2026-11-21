import os
import sys
from io import StringIO
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from repom.config import RepomConfig
from repom.postgres.config import PgAdminConfig, PostgresConfig
from repom.redis.config import RedisConfig

from fast_domain.ai.config import AiConfig, McpExternalAuthConfig, McpMount
from fast_domain.arq.config import ArqConfig
from fast_domain.assets.config import AssetConfig
from fast_domain.auth.config import AuthConfig, GoogleSignupProfile, TenantMount
from fast_domain.auth.ops import generate_rs256_keypair
from fast_domain.config import FastDomainConfig
from fast_domain.db.config import DatabaseConfig
from fast_domain.errorlog.config import ErrorLogConfig
from fast_domain.security_check import (
    SecurityCheckContext,
    fail_result,
    format_security_check_results,
    get_builtin_security_checks,
    get_configured_security_checks,
    pass_result,
    run_security_check_report,
    run_security_checks,
    warn_result,
)
from fast_domain.security_check.checks.ai import check_ai_mcp
from fast_domain.security_check.checks.auth import (
    AUTH_ENABLED_LABEL,
    AUTH_FLAGS_LABEL,
    AUTH_TENANT_MOUNTS_LABEL,
    check_auth_flags,
    check_auth_key_files,
    check_auth_production_safety,
    check_auth_tenant_mounts,
)
from fast_domain.security_check.checks.cors import check_cors
from fast_domain.security_check.checks.errorlog import (
    ERRORLOG_PERSIST_SYNCHRONOUSLY_LABEL,
    check_errorlog_persist_synchronously,
)
from fast_domain.security_check.checks.infrastructure import (
    PO_TOKEN_PROVIDER_BASE_URL_LABEL,
    check_docker_auto_start_flags,
    check_docs_disabled,
    check_exec_env,
    check_po_token_provider_base_url,
    check_screenshot_flag,
    check_sensitive_network_flags,
)
from fast_domain.security_check.checks.repom import (
    check_pgadmin,
    check_postgres_credentials,
    check_production_database_backend,
    check_redis,
    check_sql_echo,
)

FORWARDED_ALLOW_IPS_LABEL = "uvicorn forwarded_allow_ips does not trust every peer"


def _context(*, is_prod: bool = True) -> SecurityCheckContext:
    return SecurityCheckContext(
        exec_env="prod" if is_prod else "dev",
        is_prod=is_prod,
        root_path=Path.cwd(),
    )


def _statuses(results):
    return {result.label: result.status for result in results}


@pytest.fixture
def set_auth_config(monkeypatch):
    def _set_auth_config(auth, *, data_path=None):
        config_stub = SimpleNamespace(auth=auth)
        if data_path is not None:
            config_stub.data_path = data_path
        monkeypatch.setattr(
            "fast_domain.security_check.checks.auth.fast_domain_config",
            config_stub,
        )

    return _set_auth_config


def test_ai_mcp_check_reports_production_failure(monkeypatch):
    monkeypatch.setattr(
        "fast_domain.security_check.checks.ai.fast_domain_config",
        SimpleNamespace(ai=AiConfig(enable=True, mount_path="/internal-mcp")),
    )

    results = check_ai_mcp(_context())

    assert results[0].status == "FAIL"
    assert "/internal-mcp" in results[0].detail


def test_fast_domain_checks_skip_outside_production(monkeypatch):
    monkeypatch.setattr(
        "fast_domain.security_check.checks.ai.fast_domain_config",
        SimpleNamespace(ai=AiConfig(enable=True)),
    )

    assert check_ai_mcp(_context(is_prod=False)) == []
    assert check_cors(_context(is_prod=False)) == []
    assert check_auth_flags(_context(is_prod=False)) == []


def _set_ai_config(monkeypatch, ai):
    monkeypatch.setattr(
        "fast_domain.security_check.checks.ai.fast_domain_config",
        SimpleNamespace(ai=ai),
    )


def test_ai_mcp_check_passes_when_disabled_in_production(monkeypatch):
    _set_ai_config(monkeypatch, AiConfig(enable=False))

    results = check_ai_mcp(_context())

    assert [result.status for result in results] == ["PASS"]


def test_ai_mcp_check_passes_when_disabled_even_if_allowed(monkeypatch):
    _set_ai_config(monkeypatch, AiConfig(enable=False, allow_in_production=True))

    assert [result.status for result in check_ai_mcp(_context())] == ["PASS"]


def test_ai_mcp_check_fails_when_enabled_without_the_production_opt_in(monkeypatch):
    _set_ai_config(
        monkeypatch,
        AiConfig(
            enable=True,
            mount_path="/internal-mcp",
            external_auth=McpExternalAuthConfig(),
        ),
    )

    results = check_ai_mcp(_context())

    assert [result.status for result in results] == ["FAIL"]
    assert results[0].detail == "config.ai.enable=True; mount_path='/internal-mcp'"


@pytest.mark.parametrize(
    ("external_auth", "expected"),
    [
        (None, "external_auth not configured"),
        (McpExternalAuthConfig(), "external_auth configured"),
    ],
)
def test_ai_mcp_check_passes_with_the_production_opt_in(
    monkeypatch, external_auth, expected
):
    _set_ai_config(
        monkeypatch,
        AiConfig(
            enable=True,
            allow_in_production=True,
            mount_path="/internal-mcp",
            external_auth=external_auth,
        ),
    )

    results = check_ai_mcp(_context())

    assert [result.status for result in results] == ["PASS"]
    assert "/internal-mcp" in results[0].detail
    assert expected in results[0].detail


def _extra_mounts():
    return [
        McpMount(
            name="takamine",
            path="/stores/takamine/mcp",
            app_factory="domains.rakuten.mcp.server:create_mount",
            external_auth=McpExternalAuthConfig(),
            accept_admin_tokens=False,
        ),
        McpMount(
            name="ginza",
            path="/stores/ginza/mcp",
            app_factory="domains.rakuten.mcp.server:create_mount",
        ),
    ]


def test_ai_mcp_check_lists_every_mount_when_the_production_opt_in_passes(
    monkeypatch,
):
    _set_ai_config(
        monkeypatch,
        AiConfig(
            enable=True,
            allow_in_production=True,
            mount_path="/internal-mcp",
            mounts=_extra_mounts(),
        ),
    )

    results = check_ai_mcp(_context())

    assert [result.status for result in results] == ["PASS"]
    assert results[0].detail == (
        "config.ai.allow_in_production=True; mount_path='/internal-mcp'; "
        "external_auth not configured; mounts=["
        "'takamine' path='/stores/takamine/mcp' external_auth configured "
        "accept_admin_tokens=False, "
        "'ginza' path='/stores/ginza/mcp' external_auth not configured "
        "accept_admin_tokens=True]"
    )


def test_ai_mcp_check_lists_every_mount_when_it_fails(monkeypatch):
    _set_ai_config(
        monkeypatch,
        AiConfig(enable=True, mount_path="/internal-mcp", mounts=_extra_mounts()),
    )

    results = check_ai_mcp(_context())

    assert [result.status for result in results] == ["FAIL"]
    assert results[0].detail.startswith(
        "config.ai.enable=True; mount_path='/internal-mcp'; mounts=["
    )
    assert "'takamine'" in results[0].detail
    assert "'ginza'" in results[0].detail


def test_ai_mcp_check_does_not_mention_mounts_when_there_are_none(monkeypatch):
    _set_ai_config(monkeypatch, AiConfig(enable=True, allow_in_production=True))

    assert "mounts" not in check_ai_mcp(_context())[0].detail


def test_ai_mcp_check_is_a_no_op_outside_production_with_the_opt_in(monkeypatch):
    _set_ai_config(monkeypatch, AiConfig(enable=True, allow_in_production=True))

    assert check_ai_mcp(_context(is_prod=False)) == []


def test_auth_checks_reuse_production_safety_validation(monkeypatch, set_auth_config):
    auth = AuthConfig(enable=True, secret_key=None)
    set_auth_config(auth)

    results = check_auth_production_safety(_context())

    assert results[0].status == "FAIL"
    assert "secret_key" in results[0].detail


@pytest.mark.parametrize(
    ("auth", "label"),
    [
        pytest.param(
            AuthConfig(
                enable=True,
                secret_key="a-production-test-secret-that-is-long-enough",
                enable_cookie=True,
                cookie_secure=True,
                csrf_enabled=False,
            ),
            "auth.csrf_enabled is True for cookie authentication",
            id="csrf-disabled",
        ),
        pytest.param(
            AuthConfig(enable=True, secret_key="   "),
            "auth.secret_key is configured",
            id="blank-secret",
        ),
        pytest.param(
            AuthConfig(enable=True, secret_key="short"),
            "auth.secret_key is at least 32 bytes for HS* algorithms",
            id="short-secret",
        ),
        pytest.param(
            AuthConfig(
                enable=True,
                secret_key="a-production-test-secret-that-is-long-enough",
                access_token_audience=[],
            ),
            "auth mount audiences are non-empty",
            id="empty-audience",
        ),
        pytest.param(
            AuthConfig(
                enable=True,
                secret_key="a-production-test-secret-that-is-long-enough",
                enable_cookie=True,
                cookie_secure=True,
                cookie_httponly=False,
            ),
            "auth.cookie_httponly is True for cookie authentication",
            id="httponly-disabled",
        ),
    ],
)
def test_auth_flags_fail_for_new_validation_codes(auth, label, set_auth_config):
    set_auth_config(auth)

    results = check_auth_flags(_context())

    assert next(result for result in results if result.label == label).status == "FAIL"


def _set_network_config(monkeypatch, *, auth=None, uvicorn_forwarded_allow_ips=None):
    monkeypatch.setattr(
        "fast_domain.security_check.checks.infrastructure.fast_domain_config",
        SimpleNamespace(
            auth=auth or AuthConfig(),
            assets=AssetConfig(),
            uvicorn_forwarded_allow_ips=uvicorn_forwarded_allow_ips,
        ),
    )


def test_sensitive_network_flags_warn_for_risky_production_settings(monkeypatch):
    config = SimpleNamespace(
        auth=AuthConfig(
            enable=True,
            secret_key="a-production-test-secret-that-is-long-enough",
            csrf_trust_forwarded_origin=True,
            login_rate_limit_trust_forwarded_for=True,
        ),
        assets=AssetConfig(external_fetch_allow_private_networks=True),
        uvicorn_forwarded_allow_ips="*",
    )
    monkeypatch.setattr(
        "fast_domain.security_check.checks.infrastructure.fast_domain_config",
        config,
    )

    results = check_sensitive_network_flags(_context())

    assert len(results) == 4
    assert all(result.status == "WARN" for result in results)
    assert "replace, not append" in results[0].detail
    assert "replace, not append" in results[1].detail
    assert "every peer" in results[2].detail
    assert "private network addresses" in results[3].detail
    assert check_sensitive_network_flags(_context(is_prod=False)) == []


def test_forwarded_for_flag_warning_names_the_uvicorn_peer_check_bypass(monkeypatch):
    _set_network_config(
        monkeypatch, auth=AuthConfig(login_rate_limit_trust_forwarded_for=True)
    )

    result = next(
        result
        for result in check_sensitive_network_flags(_context())
        if result.label == "login_rate_limit_trust_forwarded_for is disabled"
    )

    assert result.status == "WARN"
    assert "trusted from every peer that reaches the listener" in result.detail
    assert "bypasses uvicorn's forwarded_allow_ips peer check" in result.detail
    assert "FORWARDED_ALLOW_IPS" in result.detail
    assert "replace, not append" in result.detail


@pytest.mark.parametrize(
    ("configured", "env_value", "expected_status", "expected_detail"),
    [
        pytest.param(None, None, "PASS", "'127.0.0.1' (uvicorn default)", id="default"),
        pytest.param(
            None,
            "127.0.0.1,::1",
            "PASS",
            "'127.0.0.1,::1' (FORWARDED_ALLOW_IPS)",
            id="env-list",
        ),
        pytest.param(None, "*", "WARN", "'*' (FORWARDED_ALLOW_IPS)", id="env-wildcard"),
        pytest.param(
            "*",
            "127.0.0.1",
            "WARN",
            "'*' (config.uvicorn_forwarded_allow_ips)",
            id="config-wildcard-overrides-env",
        ),
        pytest.param(
            "10.0.0.5",
            "*",
            "PASS",
            "'10.0.0.5' (config.uvicorn_forwarded_allow_ips)",
            id="config-list-overrides-env-wildcard",
        ),
    ],
)
def test_forwarded_allow_ips_check_reads_the_effective_source(
    monkeypatch, configured, env_value, expected_status, expected_detail
):
    if env_value is None:
        monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)
    else:
        monkeypatch.setenv("FORWARDED_ALLOW_IPS", env_value)
    _set_network_config(monkeypatch, uvicorn_forwarded_allow_ips=configured)

    result = next(
        result
        for result in check_sensitive_network_flags(_context())
        if result.label == FORWARDED_ALLOW_IPS_LABEL
    )

    assert result.status == expected_status
    assert expected_detail in result.detail


@pytest.mark.parametrize(
    ("value", "expected_status", "expected_detail"),
    [
        pytest.param("*", "WARN", "from every peer", id="wildcard"),
        pytest.param("0.0.0.0/0", "WARN", "Entry '0.0.0.0/0'", id="ipv4-zero-prefix"),
        pytest.param("::/0", "WARN", "Entry '::/0'", id="ipv6-zero-prefix"),
        pytest.param(
            "10.0.0.0/8,0.0.0.0/0",
            "WARN",
            "Entry '0.0.0.0/0'",
            id="zero-prefix-among-proxies",
        ),
        pytest.param("10.0.0.0/8,127.0.0.1", "PASS", "covers only the", id="proxy-list"),
        pytest.param("127.0.0.1, ::1", "PASS", "covers only the", id="whitespace-list"),
        pytest.param("not-an-ip", "WARN", "Entry 'not-an-ip' is not an IP", id="unparseable"),
        pytest.param("10.0.0.0/33", "WARN", "Entry '10.0.0.0/33' is not an IP", id="bad-prefix"),
    ],
)
def test_forwarded_allow_ips_check_flags_entries_that_trust_every_peer(
    monkeypatch, value, expected_status, expected_detail
):
    monkeypatch.delenv("FORWARDED_ALLOW_IPS", raising=False)
    _set_network_config(monkeypatch, uvicorn_forwarded_allow_ips=value)

    result = next(
        result
        for result in check_sensitive_network_flags(_context())
        if result.label == FORWARDED_ALLOW_IPS_LABEL
    )

    assert result.status == expected_status
    assert expected_detail in result.detail
    assert "fast_domain.run launch path" in result.detail


def test_auth_flags_report_disabled_auth_and_unsafe_flags(monkeypatch, set_auth_config):
    auth = AuthConfig(
        enable=False,
        cookie_secure=False,
        allow_user_registration=True,
    )
    set_auth_config(auth)

    statuses = _statuses(check_auth_flags(_context()))

    assert statuses["auth is enabled in production"] == "FAIL"
    assert statuses["auth.cookie_secure is True"] == "FAIL"
    assert statuses["allow_user_registration is enabled without production opt-in"] == "FAIL"
    assert statuses["google signup profiles"] == "PASS"


def test_auth_flags_skip_when_auth_extra_is_unavailable(monkeypatch, set_auth_config):
    auth = AuthConfig(
        enable=False,
        secret_key="prod-secret",
        algorithm="RS256",
        private_key="private-key",
        public_key="public-key",
    )
    set_auth_config(auth)
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.extra_is_available",
        lambda _extra: False,
    )

    def unexpected_collection(*_args, **_kwargs):
        raise AssertionError("auth config issues should not be collected without the auth extra")

    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.collect_auth_config_issues",
        unexpected_collection,
    )

    assert check_auth_flags(_context()) == [
        fail_result(
            AUTH_ENABLED_LABEL,
            "config.auth.enable must be True so protected endpoints enforce admin access.",
        ),
        pass_result(AUTH_FLAGS_LABEL, "skipped: auth extra is unavailable"),
    ]


def test_auth_flags_registration_label_only_reflects_the_global_flag(monkeypatch, set_auth_config):
    """A tenant_mounts-only registration issue must not fail the global label (#369)."""
    auth = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        cookie_secure=True,
        allow_user_registration=False,
        tenant_mounts=[
            TenantMount(tenant="a", base_path="/a/auth", allow_user_registration=True),
        ],
    )
    set_auth_config(auth)

    statuses = _statuses(check_auth_flags(_context()))

    assert statuses["allow_user_registration is False"] == "PASS"


def test_auth_flags_registration_label_reflects_production_opt_in(monkeypatch, set_auth_config):
    auth = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        cookie_secure=True,
        allow_user_registration=True,
        allow_user_registration_in_production=True,
    )
    set_auth_config(auth)

    results = check_auth_flags(_context())

    assert pass_result(
        "allow_user_registration is enabled with production opt-in"
    ) in results
    assert all(result.label != "allow_user_registration is False" for result in results)


def test_auth_flags_registration_rate_limit_passes_when_registration_is_disabled(
    monkeypatch, set_auth_config
):
    auth = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        cookie_secure=True,
        allow_user_registration=False,
        registration_rate_limit_enabled=False,
    )
    set_auth_config(auth)

    result = next(
        result
        for result in check_auth_flags(_context())
        if result.label == "registration rate limit is enabled for public registration"
    )

    assert result.status == "PASS"
    assert result.detail == "no public registration enabled"


def test_auth_flags_registration_rate_limit_passes_when_enabled_for_registration(
    monkeypatch, set_auth_config
):
    auth = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        cookie_secure=True,
        allow_user_registration=True,
        allow_user_registration_in_production=True,
        registration_rate_limit_enabled=True,
    )
    set_auth_config(auth)

    result = next(
        result
        for result in check_auth_flags(_context())
        if result.label == "registration rate limit is enabled for public registration"
    )

    assert result.status == "PASS"


def test_auth_flags_registration_rate_limit_fails_for_unlimited_tenant_registration(
    monkeypatch, set_auth_config
):
    auth = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        cookie_secure=True,
        allow_user_registration=False,
        registration_rate_limit_enabled=False,
        tenant_mounts=[
            TenantMount(
                tenant="tenant-a",
                base_path="/tenant-a/auth",
                allow_user_registration=True,
                allow_user_registration_in_production=True,
            ),
        ],
    )
    set_auth_config(auth)

    result = next(
        result
        for result in check_auth_flags(_context())
        if result.label == "registration rate limit is enabled for public registration"
    )

    assert result.status == "FAIL"
    assert "tenant-a" in result.detail
    assert "config.auth.registration_rate_limit_enabled=True" in result.detail


def test_auth_flags_cookie_label_follows_ctx_is_prod_not_exec_env(monkeypatch, set_auth_config):
    """The production-secure label follows ctx.is_prod even when exec_env disagrees (#571)."""
    auth = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        enable_cookie=True,
        cookie_samesite="none",
        cookie_secure=False,
        allow_user_registration=False,
    )
    set_auth_config(auth)
    ctx = SecurityCheckContext(exec_env=None, is_prod=True, root_path=Path.cwd())

    statuses = _statuses(check_auth_flags(ctx))

    assert statuses["auth.cookie_secure is True"] == "FAIL"


def test_auth_flags_report_google_signup_state_and_effective_role(monkeypatch, set_auth_config):
    path = "/auth/google/id-token"
    auth = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        google_client_id="client-id",
        google_signup_profiles=[
            GoogleSignupProfile(
                path=path,
                allow_signup=True,
                allow_signup_in_production=True,
                signup_role="visitor",
            ),
        ],
    )
    set_auth_config(auth)

    results = check_auth_flags(_context())
    statuses = _statuses(results)
    signup_result = next(
        result for result in results if result.label == f"Google signup is enabled for {path}"
    )

    assert statuses[f"Google signup is enabled for {path}"] == "WARN"
    assert statuses[f"Google signup production opt-in is enabled for {path}"] == "WARN"
    assert "visitor" in signup_result.detail


def test_auth_flags_enumerate_google_signup_profiles(monkeypatch, set_auth_config):
    auth = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        google_client_id="client-id",
        google_signup_profiles=[
            GoogleSignupProfile(
                path="/product/auth/google",
                allow_signup=True,
                signup_role="product-user",
                allow_signup_in_production=True,
            ),
        ],
    )
    set_auth_config(auth)

    results = check_auth_flags(_context())
    profile_result = next(
        result
        for result in results
        if result.label == "Google sign-in mount /product/auth/google"
    )

    assert profile_result.status == "WARN"
    assert "Signup: True" in profile_result.detail
    assert "production opt-in: True" in profile_result.detail
    assert "product-user" in profile_result.detail


def test_auth_flags_enumerate_tenant_mount_google_profiles(monkeypatch, set_auth_config):
    auth = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        tenant_mounts=[
            TenantMount(
                tenant="a",
                base_path="/a/auth",
                google=GoogleSignupProfile(
                    allow_signup=True, allow_signup_in_production=True
                ),
            ),
        ],
    )
    set_auth_config(auth)
    path = "/a/auth/google"

    results = check_auth_flags(_context())
    statuses = _statuses(results)

    assert "google signup profiles" not in statuses
    assert statuses[f"Google signup is enabled for {path}"] == "WARN"
    assert statuses[f"Google signup production opt-in is enabled for {path}"] == "WARN"
    assert statuses[f"Google sign-in mount {path}"] == "WARN"


@pytest.mark.parametrize("exec_env", ["dev", None, "staging"])
def test_auth_flags_use_ctx_is_prod_when_exec_env_disagrees(
    exec_env, monkeypatch, set_auth_config
):
    auth = AuthConfig(
        enable=True,
        secret_key="a-production-test-secret-that-is-long-enough",
        enable_cookie=True,
        cookie_secure=False,
        cookie_httponly=False,
        csrf_enabled=False,
    )
    set_auth_config(auth)
    prod_ctx = SecurityCheckContext(exec_env="prod", is_prod=True, root_path=Path.cwd())
    mismatched_ctx = SecurityCheckContext(exec_env=exec_env, is_prod=True, root_path=Path.cwd())

    prod_results = check_auth_flags(prod_ctx)
    mismatched_results = check_auth_flags(mismatched_ctx)

    assert mismatched_results == prod_results
    statuses = _statuses(mismatched_results)
    assert statuses["auth.cookie_secure is True"] == "FAIL"
    assert statuses["auth.csrf_enabled is True for cookie authentication"] == "FAIL"
    assert statuses["auth.cookie_httponly is True for cookie authentication"] == "FAIL"


def test_auth_production_safety_uses_ctx_is_prod_when_exec_env_disagrees(
    monkeypatch, set_auth_config
):
    auth = AuthConfig(
        enable=True,
        secret_key="a-production-test-secret-that-is-long-enough",
        enable_cookie=True,
        cookie_secure=False,
    )
    set_auth_config(auth)
    prod_ctx = SecurityCheckContext(exec_env="prod", is_prod=True, root_path=Path.cwd())
    mismatched_ctx = SecurityCheckContext(exec_env="dev", is_prod=True, root_path=Path.cwd())
    non_prod_ctx = SecurityCheckContext(exec_env="prod", is_prod=False, root_path=Path.cwd())

    assert check_auth_production_safety(prod_ctx)[0].status == "FAIL"
    assert check_auth_production_safety(mismatched_ctx) == check_auth_production_safety(prod_ctx)
    assert check_auth_production_safety(non_prod_ctx)[0].status == "PASS"


def test_auth_tenant_mounts_check_passes_with_no_mounts_configured(monkeypatch, set_auth_config):
    auth = AuthConfig(enable=True, secret_key="prod-secret")
    set_auth_config(auth)

    results = check_auth_tenant_mounts(_context())

    assert results == [pass_result(AUTH_TENANT_MOUNTS_LABEL, "no tenant_mounts configured")]


def test_auth_tenant_mounts_check_passes_when_mounts_are_isolated(monkeypatch, set_auth_config):
    auth = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        tenant_mounts=[TenantMount(tenant="a", base_path="/a/auth")],
    )
    set_auth_config(auth)

    results = check_auth_tenant_mounts(_context())

    assert results == [pass_result(AUTH_TENANT_MOUNTS_LABEL)]


def test_auth_tenant_mounts_check_warns_outside_production_on_duplicate_audience(monkeypatch, set_auth_config):
    auth = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        access_token_audience="shared-audience",
        tenant_mounts=[
            TenantMount(tenant="a", base_path="/a/auth", audience="shared-audience"),
        ],
    )
    set_auth_config(auth)

    results = check_auth_tenant_mounts(_context(is_prod=False))

    assert results[0].status == "WARN"
    assert "pairwise disjoint" in results[0].detail


def test_auth_tenant_mounts_check_fails_in_production_on_duplicate_cookie_name(monkeypatch, set_auth_config):
    auth = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        cookie_name="shared_cookie",
        tenant_mounts=[
            TenantMount(tenant="a", base_path="/a/auth", cookie_name="shared_cookie"),
        ],
    )
    set_auth_config(auth)

    results = check_auth_tenant_mounts(_context(is_prod=True))

    assert results[0].status == "FAIL"
    assert "cookie_name values must be unique" in results[0].detail


@pytest.mark.parametrize(
    "auth",
    [
        pytest.param(
            AuthConfig(enable=True, algorithm="HS256"),
            id="symmetric-algorithm",
        ),
        pytest.param(
            AuthConfig(enable=False, algorithm="RS256"),
            id="auth-disabled",
        ),
    ],
)
def test_auth_key_files_check_skips_when_auth_or_algorithm_disables_checks(
    set_auth_config,
    auth,
):
    set_auth_config(auth, data_path="C:/tmp/does-not-matter")

    results = check_auth_key_files(_context())

    assert _statuses(results) == {"auth key files": "PASS"}
    assert "skipped" in results[0].detail


def test_auth_key_files_check_fails_on_missing_files_in_production(monkeypatch, tmp_path, set_auth_config):
    auth = AuthConfig(enable=True, algorithm="RS256", key_id="test-key")
    set_auth_config(auth, data_path=str(tmp_path))

    results = check_auth_key_files(_context(is_prod=True))

    assert results[0].status == "FAIL"
    assert "missing key file" in results[0].detail


def test_auth_key_files_check_warns_on_missing_files_outside_production(
    monkeypatch, tmp_path, set_auth_config
):
    auth = AuthConfig(enable=True, algorithm="RS256", key_id="test-key")
    set_auth_config(auth, data_path=str(tmp_path))

    results = check_auth_key_files(_context(is_prod=False))

    assert results[0].status == "WARN"
    assert "missing key file" in results[0].detail
    assert "generate-rs256-keypair" in results[0].detail


def test_auth_key_files_check_fails_on_bad_pem_header_outside_production(
    monkeypatch, tmp_path, set_auth_config
):
    key_dir = tmp_path / "secrets" / "auth"
    key_dir.mkdir(parents=True)
    (key_dir / "test-key-private.pem").write_text("not a pem file")
    (key_dir / "test-key-public.pem").write_text("-----BEGIN PUBLIC KEY-----\n")

    auth = AuthConfig(enable=True, algorithm="RS256", key_id="test-key")
    set_auth_config(auth, data_path=str(tmp_path))

    results = check_auth_key_files(_context(is_prod=False))

    assert results[0].status == "FAIL"


def test_auth_key_files_check_warns_when_keys_are_inline_and_files_are_missing(
    monkeypatch, tmp_path, set_auth_config
):
    auth = AuthConfig(
        enable=True,
        algorithm="RS256",
        key_id="test-key",
        private_key="-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----\n",
        public_key="-----BEGIN PUBLIC KEY-----\nabc\n-----END PUBLIC KEY-----\n",
    )
    set_auth_config(auth, data_path=str(tmp_path))

    results = check_auth_key_files(_context())

    assert results[0].status == "WARN"
    assert "inline" in results[0].detail
    assert "file permission checks skipped" in results[0].detail


def _write_key_pair(tmp_path):
    key_dir = tmp_path / "secrets" / "auth"
    key_dir.mkdir(parents=True)
    private_path = key_dir / "test-key-private.pem"
    public_path = key_dir / "test-key-public.pem"
    private_path.write_text("-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----\n")
    public_path.write_text("-----BEGIN PUBLIC KEY-----\nabc\n-----END PUBLIC KEY-----\n")
    return private_path, public_path


def test_auth_key_files_check_fails_on_bad_pem_header(monkeypatch, tmp_path, set_auth_config):
    key_dir = tmp_path / "secrets" / "auth"
    key_dir.mkdir(parents=True)
    (key_dir / "test-key-private.pem").write_text("not a pem file")
    (key_dir / "test-key-public.pem").write_text("-----BEGIN PUBLIC KEY-----\n")

    auth = AuthConfig(enable=True, algorithm="RS256", key_id="test-key")
    set_auth_config(auth, data_path=str(tmp_path))

    results = check_auth_key_files(_context())

    assert results[0].status == "FAIL"
    assert "does not look like a PEM private key" in results[0].detail


def test_auth_key_files_check_passes_with_correct_permissions(monkeypatch, tmp_path, set_auth_config):
    private_path, _public_path = _write_key_pair(tmp_path)

    auth = AuthConfig(enable=True, algorithm="RS256", key_id="test-key")
    set_auth_config(auth, data_path=str(tmp_path))
    monkeypatch.setattr("fast_domain.security_check.checks.auth._IS_POSIX", True)
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth._posix_mode",
        lambda path: 0o600 if path == private_path else 0o644,
    )

    results = check_auth_key_files(_context())

    assert results == [pass_result("auth key files")]


def test_generated_key_pair_passes_file_check_with_group_umask(monkeypatch, tmp_path, set_auth_config):
    key_dir = tmp_path / "secrets" / "auth"
    previous_umask = os.umask(0o002)
    try:
        key_pair = generate_rs256_keypair(out_dir=key_dir, key_id="test-key")
    finally:
        os.umask(previous_umask)

    if os.name == "posix":
        assert key_pair.private_key_path.stat().st_mode & 0o777 == 0o600
        assert key_pair.public_key_path.stat().st_mode & 0o777 == 0o644

    auth = AuthConfig(enable=True, algorithm="RS256", key_id="test-key")
    set_auth_config(auth, data_path=str(tmp_path))

    results = check_auth_key_files(_context())

    assert results[0].status == "PASS"


def test_auth_key_files_check_fails_on_world_readable_private_key(monkeypatch, tmp_path, set_auth_config):
    _write_key_pair(tmp_path)

    auth = AuthConfig(enable=True, algorithm="RS256", key_id="test-key")
    set_auth_config(auth, data_path=str(tmp_path))
    monkeypatch.setattr("fast_domain.security_check.checks.auth._IS_POSIX", True)
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth._posix_mode",
        lambda path: 0o644,
    )

    results = check_auth_key_files(_context())

    assert results[0].status == "FAIL"
    assert "group or other" in results[0].detail


def test_auth_key_files_check_fails_on_group_writable_public_key(monkeypatch, tmp_path, set_auth_config):
    private_path, _public_path = _write_key_pair(tmp_path)

    auth = AuthConfig(enable=True, algorithm="RS256", key_id="test-key")
    set_auth_config(auth, data_path=str(tmp_path))
    monkeypatch.setattr("fast_domain.security_check.checks.auth._IS_POSIX", True)
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth._posix_mode",
        lambda path: 0o600 if path == private_path else 0o664,
    )

    results = check_auth_key_files(_context())

    assert results[0].status == "FAIL"
    assert "must not be writable by group" in results[0].detail


def test_auth_key_files_check_skips_permission_checks_on_non_posix(monkeypatch, tmp_path, set_auth_config):
    _write_key_pair(tmp_path)

    auth = AuthConfig(enable=True, algorithm="RS256", key_id="test-key")
    set_auth_config(auth, data_path=str(tmp_path))
    monkeypatch.setattr("fast_domain.security_check.checks.auth._IS_POSIX", False)

    results = check_auth_key_files(_context())

    assert results == [
        pass_result(
            "auth key files",
            "file permission checks are skipped on non-POSIX platforms",
        )
    ]


def _write_token_secret(tmp_path, *, mode: int):
    key_dir = tmp_path / "secrets" / "auth"
    key_dir.mkdir(parents=True, exist_ok=True)
    secret_path = key_dir / "token-secret.key"
    secret_path.write_text("secret")
    secret_path.chmod(mode)
    return secret_path


@pytest.mark.skipif(os.name == "nt", reason="POSIX file mode is not meaningful on Windows")
def test_auth_key_files_check_fails_on_world_readable_token_secret_with_hs256(
    monkeypatch, tmp_path, set_auth_config
):
    _write_token_secret(tmp_path, mode=0o644)

    auth = AuthConfig(enable=True, algorithm="HS256")
    set_auth_config(auth, data_path=str(tmp_path))

    results = check_auth_key_files(_context())

    assert results[0].status == "FAIL"
    assert "token-secret.key" in results[0].detail
    assert "group or other" in results[0].detail
    assert results[-1].status == "PASS"
    assert "skipped" in results[-1].detail


def test_auth_key_files_check_ignores_token_secret_with_correct_permissions(
    monkeypatch, tmp_path, set_auth_config
):
    _write_token_secret(tmp_path, mode=0o600)

    auth = AuthConfig(enable=True, algorithm="HS256")
    set_auth_config(auth, data_path=str(tmp_path))

    results = check_auth_key_files(_context())

    assert results == [
        pass_result("auth key files", "RS* key file checks skipped: algorithm is not RS*")
    ]


@pytest.mark.skipif(os.name == "nt", reason="POSIX file mode is not meaningful on Windows")
def test_auth_key_files_check_reports_token_secret_finding_alongside_pem_pass(
    monkeypatch, tmp_path, set_auth_config
):
    private_path, public_path = _write_key_pair(tmp_path)
    private_path.chmod(0o600)
    public_path.chmod(0o644)
    _write_token_secret(tmp_path, mode=0o644)

    auth = AuthConfig(enable=True, algorithm="RS256", key_id="test-key")
    set_auth_config(auth, data_path=str(tmp_path))

    results = check_auth_key_files(_context())

    assert len(results) == 2
    assert results[0].status == "FAIL"
    assert "token-secret.key" in results[0].detail
    assert results[1] == pass_result("auth key files")


def test_cors_reports_wildcard_failure_and_localhost_warning(monkeypatch):
    monkeypatch.setattr(
        "fast_domain.security_check.checks.cors.fast_domain_config",
        SimpleNamespace(
            cors_allow_origins=["*", "http://localhost:3000"],
            cors_allow_credentials=True,
        ),
    )

    statuses = _statuses(check_cors(_context()))

    assert statuses["CORS wildcard is not used with credentials"] == "FAIL"
    assert statuses["CORS production origins are not localhost"] == "WARN"


def test_infrastructure_checks_preserve_outcomes(monkeypatch):
    monkeypatch.setattr(
        "fast_domain.security_check.checks.infrastructure.fast_domain_config",
        FastDomainConfig(
            arq=ArqConfig(redis_docker_auto_start=True),
            db=DatabaseConfig(postgres_docker_auto_start=True),
            assets=AssetConfig(screenshot_enabled=True),
        ),
    )

    statuses = _statuses(
        check_docker_auto_start_flags(_context())
        + check_docs_disabled(_context())
        + check_screenshot_flag(_context())
    )

    assert statuses["redis_docker_auto_start is False"] == "FAIL"
    assert statuses["postgres_docker_auto_start is False"] == "FAIL"
    assert statuses["Swagger UI (docs_url) is disabled"] == "FAIL"
    assert statuses["screenshot_enabled is False"] == "WARN"


def _set_assets_config(monkeypatch, **assets):
    monkeypatch.setattr(
        "fast_domain.security_check.checks.infrastructure.fast_domain_config",
        FastDomainConfig(assets=AssetConfig(**assets)),
    )


def test_po_token_provider_base_url_check_fails_for_userinfo_without_echoing_it(
    monkeypatch,
):
    _set_assets_config(
        monkeypatch,
        youtube_download_po_token_provider_enabled=True,
        youtube_download_po_token_provider_base_url="http://user:secret@127.0.0.1:4416",
    )

    results = check_po_token_provider_base_url(_context())

    assert _statuses(results) == {PO_TOKEN_PROVIDER_BASE_URL_LABEL: "FAIL"}
    assert "userinfo" in results[0].detail
    assert "secret" not in results[0].detail
    assert "user:" not in results[0].detail


@pytest.mark.parametrize(
    "assets",
    [
        pytest.param(
            {
                "youtube_download_po_token_provider_enabled": True,
                "youtube_download_po_token_provider_base_url": "http://127.0.0.1:4416",
            },
            id="enabled-without-userinfo",
        ),
        pytest.param(
            {
                "youtube_download_po_token_provider_enabled": False,
                "youtube_download_po_token_provider_base_url": "http://user:secret@127.0.0.1:4416",
            },
            id="disabled",
        ),
    ],
)
def test_po_token_provider_base_url_check_passes_when_nothing_reaches_the_argv(
    monkeypatch, assets
):
    _set_assets_config(monkeypatch, **assets)

    results = check_po_token_provider_base_url(_context())

    assert _statuses(results) == {PO_TOKEN_PROVIDER_BASE_URL_LABEL: "PASS"}
    assert "secret" not in results[0].detail


def test_po_token_provider_base_url_check_skips_outside_production(monkeypatch):
    _set_assets_config(
        monkeypatch,
        youtube_download_po_token_provider_enabled=True,
        youtube_download_po_token_provider_base_url="http://user:secret@127.0.0.1:4416",
    )

    assert check_po_token_provider_base_url(_context(is_prod=False)) == []


@pytest.mark.parametrize(
    ("is_prod", "persist_synchronously", "expected_status"),
    [
        (True, True, "FAIL"),
        (False, True, "WARN"),
        (True, False, "PASS"),
        (False, False, "PASS"),
    ],
)
def test_errorlog_persist_synchronously_check_reports_by_environment(
    monkeypatch, is_prod, persist_synchronously, expected_status
):
    monkeypatch.setattr(
        "fast_domain.security_check.checks.errorlog.fast_domain_config",
        SimpleNamespace(
            errorlog=ErrorLogConfig(persist_synchronously=persist_synchronously)
        ),
    )

    results = check_errorlog_persist_synchronously(_context(is_prod=is_prod))

    assert [result.label for result in results] == [ERRORLOG_PERSIST_SYNCHRONOUSLY_LABEL]
    assert results[0].status == expected_status
    if expected_status != "PASS":
        assert "synchronous_errorlog_capture" in results[0].detail


def test_repom_checks_preserve_credential_and_infrastructure_outcomes(monkeypatch):
    repom_config = RepomConfig(
        postgres=PostgresConfig(),
        pgadmin=PgAdminConfig(),
        redis=RedisConfig(),
    )
    repom_config.enable_sqlalchemy_echo = True
    monkeypatch.setattr("fast_domain.security_check.checks.repom.repom_config", repom_config)

    statuses = _statuses(
        check_postgres_credentials(_context())
        + check_pgadmin(_context())
        + check_redis(_context())
        + check_sql_echo(_context())
    )

    assert statuses["PostgreSQL user is not the repom default"] == "FAIL"
    assert statuses["PostgreSQL password is not weak/default"] == "FAIL"
    assert statuses["pgAdmin password is not default"] == "FAIL"
    assert statuses["Redis password is set"] == "WARN"
    assert statuses["SQLAlchemy echo logging is disabled"] == "WARN"


@pytest.mark.parametrize(
    "password",
    [
        pytest.param(None, id="unset"),
        pytest.param("", id="empty"),
        pytest.param("  ", id="whitespace-only"),
    ],
)
def test_redis_check_warns_when_password_is_unset_or_blank(monkeypatch, password):
    repom_config = RepomConfig(redis=RedisConfig(password=password))
    monkeypatch.setattr("fast_domain.security_check.checks.repom.repom_config", repom_config)

    results = check_redis(_context())

    assert _statuses(results) == {"Redis password is set": "WARN"}


@pytest.mark.parametrize("password", ["CHANGE_ME", "change_me"])
def test_redis_check_fails_on_weak_password(monkeypatch, password):
    repom_config = RepomConfig(redis=RedisConfig(password=password))
    monkeypatch.setattr("fast_domain.security_check.checks.repom.repom_config", repom_config)

    statuses = _statuses(check_redis(_context()))

    assert statuses == {
        "Redis password is set": "PASS",
        "Redis password is not weak/default": "FAIL",
    }


def test_redis_check_passes_with_strong_password(monkeypatch):
    repom_config = RepomConfig(redis=RedisConfig(password="4f2c8d1a6b9e3f7c0a5d8e2b1c4f6a9d"))
    monkeypatch.setattr("fast_domain.security_check.checks.repom.repom_config", repom_config)

    statuses = _statuses(check_redis(_context()))

    assert statuses == {
        "Redis password is set": "PASS",
        "Redis password is not weak/default": "PASS",
    }


def test_redis_check_skips_outside_production(monkeypatch):
    repom_config = RepomConfig(redis=RedisConfig(password=None))
    monkeypatch.setattr("fast_domain.security_check.checks.repom.repom_config", repom_config)

    assert check_redis(_context(is_prod=False)) == []


@pytest.mark.parametrize(
    "password",
    [
        pytest.param("repom_dev", id="historical-repom-default"),
        pytest.param("CHANGE_ME", id="uppercase-placeholder"),
        pytest.param("change_me", id="lowercase-placeholder"),
    ],
)
def test_postgres_credentials_check_reports_weak_password(monkeypatch, password):
    """.env.example files ship the placeholder lowercased (e.g. mine-py's
    change_me); the comparison must catch it too, not just the exact
    CHANGE_ME casing (#391)."""
    repom_config = RepomConfig(postgres=PostgresConfig(password=password))
    monkeypatch.setattr("fast_domain.security_check.checks.repom.repom_config", repom_config)

    statuses = _statuses(check_postgres_credentials(_context()))

    assert statuses["PostgreSQL password is not weak/default"] == "FAIL"


@pytest.mark.parametrize(
    "password",
    [
        pytest.param("admin", id="historical-default"),
        pytest.param("CHANGE_ME", id="uppercase-placeholder"),
        pytest.param("change_me", id="lowercase-placeholder"),
    ],
)
def test_pgadmin_check_reports_weak_password(monkeypatch, password):
    """Same lowercase-placeholder gap as postgres, for pgAdmin (#391)."""
    repom_config = RepomConfig(pgadmin=PgAdminConfig(password=password))
    monkeypatch.setattr("fast_domain.security_check.checks.repom.repom_config", repom_config)
    assert _statuses(check_pgadmin(_context()))["pgAdmin password is not default"] == "FAIL"


def test_runner_and_formatter_include_table_and_summary():
    results = run_security_checks(
        [
            lambda ctx: [pass_result("passing")],
            lambda ctx: [fail_result("failing", "detail")],
        ],
        _context(),
    )

    report = format_security_check_results(
        exec_env="prod",
        is_prod=True,
        results=results,
    )

    assert "Environment: 'prod' - running production security checks" in report
    assert "passing" in report
    assert "Result: 1 PASS / 0 WARN / 1 FAIL" in report


def test_configured_security_checks_load_packages_from_config(monkeypatch):
    module = ModuleType("example_security_checks")
    module.SECURITY_CHECKS = (lambda ctx: [pass_result("extension")],)
    monkeypatch.setitem(sys.modules, module.__name__, module)
    config = FastDomainConfig()
    config.security_check.check_packages = module.__name__

    results = run_security_checks(get_configured_security_checks(config), _context())

    assert results == [pass_result("extension")]


def test_builtin_checks_include_fast_domain_and_repom_checks():
    labels = {
        result.label
        for check in get_builtin_security_checks()
        for result in check(_context(is_prod=False))
    }

    assert len(get_builtin_security_checks()) == 18
    assert labels == {
        "auth production safety",
        "auth key files",
        "auth tenant mount isolation",
        "EXEC_ENV is a known value",
        "Database backend is PostgreSQL in production",
        ERRORLOG_PERSIST_SYNCHRONOUSLY_LABEL,
    }


@pytest.mark.parametrize(
    ("exec_env", "expected_status"),
    [
        ("dev", "PASS"),
        ("test", "PASS"),
        ("prod", "PASS"),
        (" Production ", "PASS"),
        (None, "FAIL"),
        ("staging", "FAIL"),
        ("", "FAIL"),
    ],
)
def test_exec_env_check_accepts_only_known_values(exec_env, expected_status):
    ctx = SecurityCheckContext(exec_env=exec_env, is_prod=False, root_path=Path.cwd())

    results = check_exec_env(ctx)

    assert results[0].status == expected_status
    assert results[0].label == "EXEC_ENV is a known value"


@pytest.mark.parametrize(
    ("is_prod", "db_type", "expected_status"),
    [
        (True, "postgres", "PASS"),
        (True, "sqlite", "FAIL"),
        (True, "mysql", "FAIL"),
        (False, "postgres", "WARN"),
        (False, "sqlite", "WARN"),
    ],
)
def test_production_database_backend_check(monkeypatch, is_prod, db_type, expected_status):
    monkeypatch.setattr(
        "fast_domain.security_check.checks.repom.repom_config",
        SimpleNamespace(db_type=db_type),
    )
    ctx = _context(is_prod=is_prod)

    results = check_production_database_backend(ctx)

    assert results[0].status == expected_status
    assert results[0].label == "Database backend is PostgreSQL in production"


@pytest.mark.parametrize(
    ("result", "expected_exit_code"),
    [
        (pass_result("passes"), 0),
        (warn_result("warns"), 0),
        (fail_result("fails"), 1),
    ],
)
def test_run_security_check_report_builds_context_and_returns_exit_code(
    monkeypatch, result, expected_exit_code
):
    import fast_domain.config as fast_domain_config_module
    from fast_domain.security_check import runner

    observed_contexts = []
    config = SimpleNamespace(
        exec_env="production",
        auth=SimpleNamespace(is_production_env=lambda value: value == "production"),
        root_path="C:/application",
    )

    def check(ctx):
        observed_contexts.append(ctx)
        return [result]

    monkeypatch.setattr(fast_domain_config_module, "config", config)
    monkeypatch.setattr(runner, "get_builtin_security_checks", lambda: (check,))
    monkeypatch.setattr(runner, "get_configured_security_checks", lambda cfg: ())
    output = StringIO()

    exit_code = run_security_check_report(stream=output)

    assert exit_code == expected_exit_code
    assert observed_contexts == [
        SecurityCheckContext(
            exec_env="production",
            is_prod=True,
            root_path=Path("C:/application"),
        )
    ]
    assert result.label in output.getvalue()
