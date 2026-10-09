"""Runner and formatter for production security checks."""

from importlib import import_module
from typing import Iterable

from fast_domain.security_check.context import (
    SecurityCheck,
    SecurityCheckContext,
    SecurityCheckResult,
)


def get_builtin_security_checks() -> tuple[SecurityCheck, ...]:
    from fast_domain.security_check.checks.ai import check_ai_mcp
    from fast_domain.security_check.checks.auth import (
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
        check_sensitive_network_flags,
    )
    from fast_domain.security_check.checks.repom import (
        check_pgadmin,
        check_postgres_credentials,
        check_redis,
        check_sql_echo,
    )

    return (
        check_postgres_credentials,
        check_pgadmin,
        check_redis,
        check_ai_mcp,
        check_auth_production_safety,
        check_auth_key_files,
        check_auth_tenant_mounts,
        check_cors,
        check_sql_echo,
        check_docker_auto_start_flags,
        check_docs_disabled,
        check_auth_flags,
        check_sensitive_network_flags,
        check_screenshot_flag,
    )


def get_configured_security_checks(cfg: object) -> tuple[SecurityCheck, ...]:
    checks: list[SecurityCheck] = []
    for package in cfg.security_check.get_check_packages():
        module = import_module(package)
        package_checks = getattr(module, "SECURITY_CHECKS", ())
        checks.extend(package_checks)
    return tuple(checks)


def run_security_checks(
    checks: Iterable[SecurityCheck], ctx: SecurityCheckContext
) -> list[SecurityCheckResult]:
    results: list[SecurityCheckResult] = []
    for check in checks:
        results.extend(check(ctx))
    return results


def format_security_check_results(
    *, exec_env: str | None, is_prod: bool, results: list[SecurityCheckResult]
) -> str:
    environment_detail = (
        "running production security checks"
        if is_prod
        else "production-only checks were skipped"
    )
    col_w = 48
    passed = sum(1 for result in results if result.status == "PASS")
    failed = sum(1 for result in results if result.status == "FAIL")
    warned = sum(1 for result in results if result.status == "WARN")
    lines = [
        f"Environment: {exec_env!r} - {environment_detail}",
        "",
        f"{'Check':<{col_w}}  STATUS  Detail",
        "-" * 88,
    ]
    for result in results:
        marker = {"PASS": "OK", "FAIL": "!!", "WARN": "!"}.get(
            result.status, "  "
        )
        lines.append(
            f"{result.label:<{col_w}}  {marker} {result.status:<4}  {result.detail}"
        )
    lines.extend(
        [
            "-" * 88,
            f"Result: {passed} PASS / {warned} WARN / {failed} FAIL",
        ]
    )
    return "\n" + "\n".join(lines)


def print_security_check_results(
    *, exec_env: str | None, is_prod: bool, results: list[SecurityCheckResult]
) -> None:
    print(format_security_check_results(exec_env=exec_env, is_prod=is_prod, results=results))
