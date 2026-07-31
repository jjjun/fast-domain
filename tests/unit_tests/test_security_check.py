import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

from repom.config import RepomConfig
from repom.postgres.config import PgAdminConfig, PostgresConfig
from repom.redis.config import RedisConfig

from fast_domain.ai.config import AiConfig
from fast_domain.arq.config import ArqConfig
from fast_domain.assets.config import AssetConfig
from fast_domain.auth.config import AuthConfig, GoogleSignupProfile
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
    check_auth_flags,
    check_auth_production_safety,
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
    assert statuses["allow_user_registration is False"] == "FAIL"
    assert statuses["google_allow_signup is disabled"] == "PASS"
    assert statuses["google_allow_signup_in_production is disabled"] == "PASS"


def test_auth_flags_report_google_signup_state_and_effective_role(monkeypatch):
    auth = AuthConfig(
        enable=True,
        secret_key="prod-secret",
        google_enable=True,
        google_client_id="client-id",
        google_allow_signup=True,
        google_allow_signup_in_production=True,
        google_signup_role="visitor",
    )
    monkeypatch.setattr(
        "fast_domain.security_check.checks.auth.fast_domain_config",
        SimpleNamespace(auth=auth),
    )

    results = check_auth_flags(_context())
    statuses = _statuses(results)
    signup_result = next(
        result for result in results if result.label == "google_allow_signup is enabled"
    )

    assert statuses["google_allow_signup is enabled"] == "WARN"
    assert statuses["google_allow_signup_in_production is enabled"] == "WARN"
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
    assert labels == {"auth production safety"}
