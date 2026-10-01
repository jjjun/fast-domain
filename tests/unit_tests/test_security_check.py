import os
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

from repom.config import RepomConfig
from repom.postgres.config import PgAdminConfig, PostgresConfig
from repom.redis.config import RedisConfig

from fast_domain.ai.config import AiConfig
from fast_domain.arq.config import ArqConfig
from fast_domain.assets.config import AssetConfig
from fast_domain.auth.config import AuthConfig, GoogleSignupProfile, TenantMount
from fast_domain.auth.ops import generate_rs256_keypair
from fast_domain.config import FastDomainConfig
from fast_domain.db.config import DatabaseConfig
from fast_domain.security_check import (
    SecurityCheckContext,
    fail_result,
    format_security_check_results,
    get_builtin_security_checks,
    get_configured_security_checks,
    pass_result,
    run_security_checks,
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
from fast_domain.security_check.checks.infrastructure import (
    check_docker_auto_start_flags,
    check_docs_disabled,
    check_screenshot_flag,
)
from fast_domain.security_check.checks.repom import (
    check_pgadmin,
    check_postgres_credentials,
    check_redis,
    check_sql_echo,
)


def _context(*, is_prod: bool = True) -> SecurityCheckContext:
    return SecurityCheckContext(
        exec_env="prod" if is_prod else "dev",
        is_prod=is_prod,
        root_path=Path.cwd(),
    )


def _statuses(results):
    return {result.label: result.status for result in results}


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


def test_auth_checks_reuse_production_safety_validation(monkeypatch):
    auth = AuthConfig(enable=True, secret_key=None)
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth),
    )

    results = check_auth_production_safety(_context())

    assert results[0].status == "FAIL"
    assert "secret_key" in results[0].detail


def test_auth_flags_report_disabled_auth_and_unsafe_flags(monkeypatch):
    auth = AuthConfig(
        enable=False,
        cookie_secure=False,
        allow_user_registration=True,
    )
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth),
    )

    statuses = _statuses(check_auth_flags(_context()))

    assert statuses["auth is enabled in production"] == "FAIL"
    assert statuses["auth.cookie_secure is True"] == "FAIL"
    assert statuses["allow_user_registration is enabled without production opt-in"] == "FAIL"
    assert statuses["google signup profiles"] == "PASS"


def test_auth_flags_skip_when_auth_extra_is_unavailable(monkeypatch):
    auth = AuthConfig(
        enable=False,
        secret_key="prod-secret",
        algorithm="RS256",
        private_key="private-key",
        public_key="public-key",
    )
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth),
    )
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


def test_auth_flags_registration_label_only_reflects_the_global_flag(monkeypatch):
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
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth),
    )

    statuses = _statuses(check_auth_flags(_context()))

    assert statuses["allow_user_registration is False"] == "PASS"


def test_auth_flags_registration_label_reflects_production_opt_in(monkeypatch):
    auth = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        cookie_secure=True,
        allow_user_registration=True,
        allow_user_registration_in_production=True,
    )
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth),
    )

    results = check_auth_flags(_context())

    assert pass_result(
        "allow_user_registration is enabled with production opt-in"
    ) in results
    assert all(result.label != "allow_user_registration is False" for result in results)


def test_auth_flags_cookie_label_only_reflects_the_production_secure_rule(monkeypatch):
    """A samesite=none-only cookie issue must not fail the production-secure label (#369)."""
    auth = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        enable_cookie=True,
        cookie_samesite="none",
        cookie_secure=False,
        allow_user_registration=False,
    )
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth),
    )
    ctx = SecurityCheckContext(exec_env=None, is_prod=True, root_path=Path.cwd())

    statuses = _statuses(check_auth_flags(ctx))

    assert statuses["auth.cookie_secure is True"] == "PASS"


def test_auth_flags_report_google_signup_state_and_effective_role(monkeypatch):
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
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth),
    )

    results = check_auth_flags(_context())
    statuses = _statuses(results)
    signup_result = next(
        result for result in results if result.label == f"Google signup is enabled for {path}"
    )

    assert statuses[f"Google signup is enabled for {path}"] == "WARN"
    assert statuses[f"Google signup production opt-in is enabled for {path}"] == "WARN"
    assert "visitor" in signup_result.detail


def test_auth_flags_enumerate_google_signup_profiles(monkeypatch):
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
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth),
    )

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


def test_auth_tenant_mounts_check_passes_with_no_mounts_configured(monkeypatch):
    auth = AuthConfig(enable=True, secret_key="prod-secret")
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth),
    )

    results = check_auth_tenant_mounts(_context())

    assert results == [pass_result(AUTH_TENANT_MOUNTS_LABEL, "no tenant_mounts configured")]


def test_auth_tenant_mounts_check_passes_when_mounts_are_isolated(monkeypatch):
    auth = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        tenant_mounts=[TenantMount(tenant="a", base_path="/a/auth")],
    )
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth),
    )

    results = check_auth_tenant_mounts(_context())

    assert results == [pass_result(AUTH_TENANT_MOUNTS_LABEL)]


def test_auth_tenant_mounts_check_warns_outside_production_on_duplicate_audience(monkeypatch):
    auth = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        access_token_audience="shared-audience",
        tenant_mounts=[
            TenantMount(tenant="a", base_path="/a/auth", audience="shared-audience"),
        ],
    )
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth),
    )

    results = check_auth_tenant_mounts(_context(is_prod=False))

    assert results[0].status == "WARN"
    assert "pairwise disjoint" in results[0].detail


def test_auth_tenant_mounts_check_fails_in_production_on_duplicate_cookie_name(monkeypatch):
    auth = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        cookie_name="shared_cookie",
        tenant_mounts=[
            TenantMount(tenant="a", base_path="/a/auth", cookie_name="shared_cookie"),
        ],
    )
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth),
    )

    results = check_auth_tenant_mounts(_context(is_prod=True))

    assert results[0].status == "FAIL"
    assert "cookie_name values must be unique" in results[0].detail


def test_auth_key_files_check_skips_when_algorithm_is_not_asymmetric(monkeypatch):
    auth = AuthConfig(enable=True, algorithm="HS256")
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth, data_path="C:/tmp/does-not-matter"),
    )

    results = check_auth_key_files(_context())

    assert _statuses(results) == {"auth key files": "PASS"}
    assert "skipped" in results[0].detail


def test_auth_key_files_check_skips_when_auth_is_disabled(monkeypatch):
    auth = AuthConfig(enable=False, algorithm="RS256")
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth, data_path="C:/tmp/does-not-matter"),
    )

    results = check_auth_key_files(_context())

    assert _statuses(results) == {"auth key files": "PASS"}
    assert "skipped" in results[0].detail


def test_auth_key_files_check_fails_on_missing_files_in_production(monkeypatch, tmp_path):
    auth = AuthConfig(enable=True, algorithm="RS256", key_id="test-key")
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth, data_path=str(tmp_path)),
    )

    results = check_auth_key_files(_context(is_prod=True))

    assert results[0].status == "FAIL"
    assert "missing key file" in results[0].detail


def test_auth_key_files_check_warns_on_missing_files_outside_production(
    monkeypatch, tmp_path
):
    auth = AuthConfig(enable=True, algorithm="RS256", key_id="test-key")
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth, data_path=str(tmp_path)),
    )

    results = check_auth_key_files(_context(is_prod=False))

    assert results[0].status == "WARN"
    assert "missing key file" in results[0].detail
    assert "generate-rs256-keypair" in results[0].detail


def test_auth_key_files_check_fails_on_bad_pem_header_outside_production(
    monkeypatch, tmp_path
):
    key_dir = tmp_path / "secrets" / "auth"
    key_dir.mkdir(parents=True)
    (key_dir / "test-key-private.pem").write_text("not a pem file")
    (key_dir / "test-key-public.pem").write_text("-----BEGIN PUBLIC KEY-----\n")

    auth = AuthConfig(enable=True, algorithm="RS256", key_id="test-key")
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth, data_path=str(tmp_path)),
    )

    results = check_auth_key_files(_context(is_prod=False))

    assert results[0].status == "FAIL"


def test_auth_key_files_check_warns_when_keys_are_inline_and_files_are_missing(
    monkeypatch, tmp_path
):
    auth = AuthConfig(
        enable=True,
        algorithm="RS256",
        key_id="test-key",
        private_key="-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----\n",
        public_key="-----BEGIN PUBLIC KEY-----\nabc\n-----END PUBLIC KEY-----\n",
    )
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth, data_path=str(tmp_path)),
    )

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


def test_auth_key_files_check_fails_on_bad_pem_header(monkeypatch, tmp_path):
    key_dir = tmp_path / "secrets" / "auth"
    key_dir.mkdir(parents=True)
    (key_dir / "test-key-private.pem").write_text("not a pem file")
    (key_dir / "test-key-public.pem").write_text("-----BEGIN PUBLIC KEY-----\n")

    auth = AuthConfig(enable=True, algorithm="RS256", key_id="test-key")
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth, data_path=str(tmp_path)),
    )

    results = check_auth_key_files(_context())

    assert results[0].status == "FAIL"
    assert "does not look like a PEM private key" in results[0].detail


def test_auth_key_files_check_passes_with_correct_permissions(monkeypatch, tmp_path):
    private_path, _public_path = _write_key_pair(tmp_path)

    auth = AuthConfig(enable=True, algorithm="RS256", key_id="test-key")
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth, data_path=str(tmp_path)),
    )
    monkeypatch.setattr("fast_domain.security_check.checks.auth._IS_POSIX", True)
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth._posix_mode",
        lambda path: 0o600 if path == private_path else 0o644,
    )

    results = check_auth_key_files(_context())

    assert results == [pass_result("auth key files")]


def test_generated_key_pair_passes_file_check_with_group_umask(monkeypatch, tmp_path):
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
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth, data_path=str(tmp_path)),
    )

    results = check_auth_key_files(_context())

    assert results[0].status == "PASS"


def test_auth_key_files_check_fails_on_world_readable_private_key(monkeypatch, tmp_path):
    _write_key_pair(tmp_path)

    auth = AuthConfig(enable=True, algorithm="RS256", key_id="test-key")
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth, data_path=str(tmp_path)),
    )
    monkeypatch.setattr("fast_domain.security_check.checks.auth._IS_POSIX", True)
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth._posix_mode",
        lambda path: 0o644,
    )

    results = check_auth_key_files(_context())

    assert results[0].status == "FAIL"
    assert "group or other" in results[0].detail


def test_auth_key_files_check_fails_on_group_writable_public_key(monkeypatch, tmp_path):
    private_path, _public_path = _write_key_pair(tmp_path)

    auth = AuthConfig(enable=True, algorithm="RS256", key_id="test-key")
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth, data_path=str(tmp_path)),
    )
    monkeypatch.setattr("fast_domain.security_check.checks.auth._IS_POSIX", True)
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth._posix_mode",
        lambda path: 0o600 if path == private_path else 0o664,
    )

    results = check_auth_key_files(_context())

    assert results[0].status == "FAIL"
    assert "must not be writable by group" in results[0].detail


def test_auth_key_files_check_skips_permission_checks_on_non_posix(monkeypatch, tmp_path):
    _write_key_pair(tmp_path)

    auth = AuthConfig(enable=True, algorithm="RS256", key_id="test-key")
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth, data_path=str(tmp_path)),
    )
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


def test_auth_key_files_check_fails_on_world_readable_token_secret_with_hs256(
    monkeypatch, tmp_path
):
    _write_token_secret(tmp_path, mode=0o644)

    auth = AuthConfig(enable=True, algorithm="HS256")
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth, data_path=str(tmp_path)),
    )

    results = check_auth_key_files(_context())

    assert results[0].status == "FAIL"
    assert "token-secret.key" in results[0].detail
    assert "group or other" in results[0].detail
    assert results[-1].status == "PASS"
    assert "skipped" in results[-1].detail


def test_auth_key_files_check_ignores_token_secret_with_correct_permissions(
    monkeypatch, tmp_path
):
    _write_token_secret(tmp_path, mode=0o600)

    auth = AuthConfig(enable=True, algorithm="HS256")
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth, data_path=str(tmp_path)),
    )

    results = check_auth_key_files(_context())

    assert results == [
        pass_result("auth key files", "RS* key file checks skipped: algorithm is not RS*")
    ]


def test_auth_key_files_check_reports_token_secret_finding_alongside_pem_pass(
    monkeypatch, tmp_path
):
    private_path, public_path = _write_key_pair(tmp_path)
    private_path.chmod(0o600)
    public_path.chmod(0o644)
    _write_token_secret(tmp_path, mode=0o644)

    auth = AuthConfig(enable=True, algorithm="RS256", key_id="test-key")
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth, data_path=str(tmp_path)),
    )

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


def test_postgres_credentials_check_reports_historical_default_as_weak(monkeypatch):
    """repom's PostgresConfig default moved to CHANGE_ME; repom_dev must stay flagged (#389)."""
    repom_config = RepomConfig(postgres=PostgresConfig(password="repom_dev"))
    monkeypatch.setattr("fast_domain.security_check.checks.repom.repom_config", repom_config)

    statuses = _statuses(check_postgres_credentials(_context()))

    assert statuses["PostgreSQL password is not weak/default"] == "FAIL"


def test_postgres_credentials_check_reports_change_me_placeholder_as_weak(monkeypatch):
    repom_config = RepomConfig(postgres=PostgresConfig(password="CHANGE_ME"))
    monkeypatch.setattr("fast_domain.security_check.checks.repom.repom_config", repom_config)

    statuses = _statuses(check_postgres_credentials(_context()))

    assert statuses["PostgreSQL password is not weak/default"] == "FAIL"


def test_postgres_credentials_check_reports_lowercase_change_me_as_weak(monkeypatch):
    """.env.example files ship the placeholder lowercased (e.g. mine-py's
    change_me); the comparison must catch it too, not just the exact
    CHANGE_ME casing (#391)."""
    repom_config = RepomConfig(postgres=PostgresConfig(password="change_me"))
    monkeypatch.setattr("fast_domain.security_check.checks.repom.repom_config", repom_config)

    statuses = _statuses(check_postgres_credentials(_context()))

    assert statuses["PostgreSQL password is not weak/default"] == "FAIL"


def test_pgadmin_check_reports_historical_default_and_placeholder_as_weak(monkeypatch):
    historical_default = RepomConfig(pgadmin=PgAdminConfig(password="admin"))
    monkeypatch.setattr(
        "fast_domain.security_check.checks.repom.repom_config", historical_default
    )
    assert _statuses(check_pgadmin(_context()))["pgAdmin password is not default"] == "FAIL"

    change_me_placeholder = RepomConfig(pgadmin=PgAdminConfig(password="CHANGE_ME"))
    monkeypatch.setattr(
        "fast_domain.security_check.checks.repom.repom_config", change_me_placeholder
    )
    assert _statuses(check_pgadmin(_context()))["pgAdmin password is not default"] == "FAIL"


def test_pgadmin_check_reports_lowercase_change_me_as_weak(monkeypatch):
    """Same lowercase-placeholder gap as postgres, for pgAdmin (#391)."""
    lowercase_change_me = RepomConfig(pgadmin=PgAdminConfig(password="change_me"))
    monkeypatch.setattr(
        "fast_domain.security_check.checks.repom.repom_config", lowercase_change_me
    )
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

    assert get_builtin_security_checks()
    assert labels == {"auth production safety", "auth key files", "auth tenant mount isolation"}
