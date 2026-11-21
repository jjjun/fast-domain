from fast_domain.config import config as fast_domain_config
from fast_domain.security_check.context import (
    SecurityCheckContext,
    SecurityCheckResult,
    fail_result,
    pass_result,
)

API_MCP_DISABLED_LABEL = "API MCP server disabled or explicitly allowed"


def _mounts_detail(mounts) -> str:
    """List every extra mount (config.ai.mounts); empty when there is none."""
    if not mounts:
        return ""
    described = []
    for mount in mounts:
        has_bundle = mount.external_auth is not None
        external_auth = "configured" if has_bundle else "not configured"
        described.append(
            f"{mount.name!r} path={mount.path!r} external_auth {external_auth} "
            f"accept_admin_tokens={mount.accept_admin_tokens}"
        )
    return f"; mounts=[{', '.join(described)}]"


def check_ai_mcp(ctx: SecurityCheckContext) -> list[SecurityCheckResult]:
    if not ctx.is_prod:
        return []

    ai_config = fast_domain_config.ai
    if ai_config.enable:
        mounts = _mounts_detail(ai_config.mounts)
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
                    f"external_auth {external_auth}{mounts}",
                )
            ]
        return [
            fail_result(
                API_MCP_DISABLED_LABEL,
                f"config.ai.enable=True; mount_path={ai_config.mount_path!r}{mounts}",
            )
        ]
    return [pass_result(API_MCP_DISABLED_LABEL)]
