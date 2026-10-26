from fast_domain.config import config as fast_domain_config
from fast_domain.security_check.context import (
    SecurityCheckContext,
    SecurityCheckResult,
    fail_result,
    pass_result,
    warn_result,
)

ERRORLOG_PERSIST_SYNCHRONOUSLY_LABEL = "errorlog.persist_synchronously is disabled"


def check_errorlog_persist_synchronously(
    ctx: SecurityCheckContext,
) -> list[SecurityCheckResult]:
    """Report the test-only synchronous error-log persistence flag."""
    if not fast_domain_config.errorlog.persist_synchronously:
        return [pass_result(ERRORLOG_PERSIST_SYNCHRONOUSLY_LABEL)]

    detail = (
        "Every captured error is written on the request path. The flag is only for "
        "fast_domain.testing.synchronous_errorlog_capture and test configuration."
    )
    if ctx.is_prod:
        return [fail_result(ERRORLOG_PERSIST_SYNCHRONOUSLY_LABEL, detail)]
    return [warn_result(ERRORLOG_PERSIST_SYNCHRONOUSLY_LABEL, detail)]
