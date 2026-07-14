from fast_domain.config import config as fast_domain_config
from fast_domain.security_check.context import (
    SecurityCheckContext,
    SecurityCheckResult,
    fail_result,
    pass_result,
    warn_result,
)


def check_cors(ctx: SecurityCheckContext) -> list[SecurityCheckResult]:
    if not ctx.is_prod:
        return []
    origins = list(fast_domain_config.cors_allow_origins or [])
    credentials = fast_domain_config.cors_allow_credentials
    results: list[SecurityCheckResult] = []
    if "*" in origins and credentials:
        results.append(
            fail_result(
                "CORS wildcard is not used with credentials",
                "cors_allow_origins contains '*' and credentials are enabled.",
            )
        )
    else:
        results.append(pass_result("CORS wildcard is not used with credentials"))

    localhost_origins = [
        origin for origin in origins if "localhost" in origin or "127.0.0.1" in origin
    ]
    if localhost_origins:
        results.append(
            warn_result(
                "CORS production origins are not localhost",
                ", ".join(localhost_origins),
            )
        )
    else:
        results.append(pass_result("CORS production origins are not localhost"))
    return results
