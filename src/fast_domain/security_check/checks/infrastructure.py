from fast_domain.config import config as fast_domain_config
from fast_domain.security_check.context import (
    SecurityCheckContext,
    SecurityCheckResult,
    fail_result,
    pass_result,
    warn_result,
)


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
