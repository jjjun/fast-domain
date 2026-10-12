from fast_domain.config import config as fast_domain_config
from fast_domain.security_check.context import (
    SecurityCheckContext,
    SecurityCheckResult,
    fail_result,
    pass_result,
    warn_result,
)

_KNOWN_EXEC_ENVS = {"dev", "test", "prod", "production"}


def check_exec_env(ctx: SecurityCheckContext) -> list[SecurityCheckResult]:
    """Report whether EXEC_ENV names a supported execution environment."""
    if (
        isinstance(ctx.exec_env, str)
        and ctx.exec_env.strip().lower() in _KNOWN_EXEC_ENVS
    ):
        return [pass_result("EXEC_ENV is a known value")]
    return [
        fail_result(
            "EXEC_ENV is a known value",
            f"current value: {ctx.exec_env!r}; expected dev, test, prod, or production.",
        )
    ]


def check_docker_auto_start_flags(
    ctx: SecurityCheckContext,
) -> list[SecurityCheckResult]:
    if not ctx.is_prod:
        return []
    results: list[SecurityCheckResult] = []
    if not fast_domain_config.arq.redis_docker_auto_start:
        results.append(pass_result("redis_docker_auto_start is False"))
    else:
        results.append(
            fail_result(
                "redis_docker_auto_start is False",
                "Production Redis must be managed by infrastructure.",
            )
        )

    if not fast_domain_config.db.postgres_docker_auto_start:
        results.append(pass_result("postgres_docker_auto_start is False"))
    else:
        results.append(
            fail_result(
                "postgres_docker_auto_start is False",
                "Production PostgreSQL must be managed by infrastructure.",
            )
        )
    return results


def check_docs_disabled(ctx: SecurityCheckContext) -> list[SecurityCheckResult]:
    if not ctx.is_prod:
        return []
    results: list[SecurityCheckResult] = []
    docs_checks = (
        ("Swagger UI (docs_url) is disabled", fast_domain_config.docs_url),
        ("ReDoc (redoc_url) is disabled", fast_domain_config.redoc_url),
        ("OpenAPI JSON (openapi_url) is disabled", fast_domain_config.openapi_url),
    )
    for label, value in docs_checks:
        if value is None:
            results.append(pass_result(label))
        else:
            results.append(fail_result(label, f"current value: {value!r}"))
    return results


def check_screenshot_flag(ctx: SecurityCheckContext) -> list[SecurityCheckResult]:
    if not ctx.is_prod:
        return []
    if not fast_domain_config.assets.screenshot_enabled:
        return [pass_result("screenshot_enabled is False")]
    return [
        warn_result(
            "screenshot_enabled is False",
            "Confirm production screenshot support is intentional.",
        )
    ]


def check_sensitive_network_flags(ctx: SecurityCheckContext) -> list[SecurityCheckResult]:
    if not ctx.is_prod:
        return []

    config = fast_domain_config
    forwarded_header_checks = (
        (
            "csrf_trust_forwarded_origin is disabled",
            config.auth.csrf_trust_forwarded_origin,
            "A trusted proxy must replace, not append, Forwarded, "
            "X-Forwarded-Proto, and X-Forwarded-Host before forwarding requests.",
        ),
        (
            "login_rate_limit_trust_forwarded_for is disabled",
            config.auth.login_rate_limit_trust_forwarded_for,
            "A trusted proxy must replace, not append, X-Forwarded-For before forwarding "
            "login and registration rate-limit requests; nginx $proxy_add_x_forwarded_for "
            "appends client input.",
        ),
    )
    results: list[SecurityCheckResult] = []
    for label, enabled, detail in forwarded_header_checks:
        if enabled:
            results.append(warn_result(label, detail))
        else:
            results.append(pass_result(label))

    asset_label = "assets.external_fetch_allow_private_networks is disabled"
    if config.assets.external_fetch_allow_private_networks:
        results.append(
            warn_result(
                asset_label,
                "External asset fetches can access private network addresses; "
                "enable this only when intentional.",
            )
        )
    else:
        results.append(pass_result(asset_label))
    return results
