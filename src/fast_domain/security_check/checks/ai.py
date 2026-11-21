from fast_domain.config import config as fast_domain_config
from fast_domain.security_check.context import (
    SecurityCheckContext,
    SecurityCheckResult,
    fail_result,
    pass_result,
)

API_MCP_DISABLED_LABEL = "API MCP server disabled or explicitly allowed"


def check_ai_mcp(ctx: SecurityCheckContext) -> list[SecurityCheckResult]:
    if not ctx.is_prod:
        return []

    ai_config = fast_domain_config.ai
    if ai_config.enable:
        if ai_config.allow_in_production:
            external_auth = (
                "configured"
                if ai_config.external_auth is not None
                else "not configured"
            )
            return [
                pass_result(
                    API_MCP_DISABLED_LABEL,
                    "config.ai.allow_in_production=True; "
                    f"mount_path={ai_config.mount_path!r}; "
                    f"external_auth {external_auth}",
                )
            ]
        return [
            fail_result(
                API_MCP_DISABLED_LABEL,
                f"config.ai.enable=True; mount_path={ai_config.mount_path!r}",
            )
        ]
    return [pass_result(API_MCP_DISABLED_LABEL)]
