"""API wiring for the ai feature.

Responsibilities (performed once at app startup via ``ai_lifespan``):

1. Register the built-in task log tools when
   ``config.ai.expose_builtin_task_log_tools`` is true.
2. Import every package in ``config.ai.tool_packages`` so downstream tools
   register themselves as an import side effect (mirrors the dynamic
   ``assets.task_packages`` resolution).
3. Mount the auth-guarded MCP streamable HTTP ASGI app at
   ``config.ai.mount_path``.

The session manager task group is owned by ``server.mcp_session_lifespan``,
which this lifespan wraps.
"""

from __future__ import annotations

import contextlib
from importlib import import_module
from typing import Any, AsyncIterator

from basekit.logging import get_logger
from starlette.routing import Mount

from fast_domain.ai.api.auth_guard import AuthGuardASGIApp
from fast_domain.ai.server import handle_streamable_http, mcp_session_lifespan
from fast_domain.config import config

logger = get_logger(
    __name__.removeprefix("fast_domain."),
    logger_name="fast_domain",
    log_file_path=config.log_file_path,
    sqlalchemy_echo=getattr(config, "enable_sqlalchemy_echo", False),
    sqlalchemy_echo_level=getattr(config, "sqlalchemy_echo_level", "INFO"),
)


def register_ai_tools(cfg: Any) -> None:
    """Register built-in tools and import configured tool packages.

    Registration is idempotent: the registry keys tools by name and importing a
    module twice is a no-op, so re-running this is safe.
    """
    if cfg.ai.expose_builtin_task_log_tools:
        import_module("fast_domain.ai.tools.task_logs")
    if cfg.ai.expose_builtin_error_log_tools and getattr(cfg.errorlog, "enable", False):
        import_module("fast_domain.ai.tools.error_logs")

    for package in cfg.ai.get_tool_packages():
        try:
            import_module(package)
        except Exception:
            logger.exception("Failed to import ai tool package '%s'", package)
            raise


def _is_already_mounted(app: Any, mount_path: str) -> bool:
    for route in app.router.routes:
        if isinstance(route, Mount) and route.path == mount_path:
            return True
    return False


def mount_ai_app(app: Any, cfg: Any) -> None:
    """Mount the auth-guarded MCP ASGI app at ``config.ai.mount_path``."""
    mount_path = cfg.ai.mount_path
    if _is_already_mounted(app, mount_path):
        return
    app.mount(mount_path, AuthGuardASGIApp(handle_streamable_http))
    logger.info("Mounted MCP server at %s", mount_path)


def setup_ai_feature(app: Any, cfg: Any | None = None) -> None:
    """Register tools and mount the MCP app (idempotent)."""
    cfg = cfg or config
    cfg.validate_http_security()
    register_ai_tools(cfg)
    mount_ai_app(app, cfg)


@contextlib.asynccontextmanager
async def ai_lifespan(app: Any) -> AsyncIterator[None]:
    """App lifespan for the ai feature: setup, then run the MCP session manager."""
    setup_ai_feature(app, config)
    async with mcp_session_lifespan(app):
        yield


__all__ = [
    "ai_lifespan",
    "mount_ai_app",
    "register_ai_tools",
    "setup_ai_feature",
]
