"""API wiring for the ai feature.

Responsibilities (performed once at app startup via ``ai_lifespan``):

1. Register the built-in task log tools when
   ``config.ai.expose_builtin_task_log_tools`` is true, and the built-in error
   log tools when ``config.ai.expose_builtin_error_log_tools`` and
   ``config.errorlog.enable`` are true.
2. Import every package in ``config.ai.tool_packages`` so downstream tools
   register themselves as an import side effect (mirrors the dynamic
   ``assets.task_packages`` resolution).
3. Mount the auth-guarded MCP streamable HTTP ASGI app at
   ``config.ai.mount_path`` and serve the exact path through the same guard.
4. When ``config.ai.external_auth`` is set, validate it, give it to the guard
   and publish the RFC 9728 protected resource metadata route.
5. Validate ``config.ai.mounts`` and register each extra mount behind its own
   guard (``api/mounts.py``). The mount's ``app_factory`` runs at startup, in
   ``ai_lifespan``.

The session manager task group is owned by ``server.mcp_session_lifespan``,
which this lifespan wraps. The lifespans of the extra mounts are entered after
it and left in reverse order.
"""

from __future__ import annotations

import contextlib
from importlib import import_module
from typing import Any, AsyncIterator

from starlette.routing import Mount

from fast_domain import get_fast_domain_logger
from fast_domain.ai.api.auth_guard import AuthGuardASGIApp
from fast_domain.ai.api.mounts import (
    build_extra_mounts,
    mount_extra_app,
    start_extra_mounts,
    validate_mounts,
)
from fast_domain.ai.api.protected_resource import register_metadata_route
from fast_domain.ai.config import McpExternalAuthConfig
from fast_domain.ai.server import handle_streamable_http, mcp_session_lifespan
from fast_domain.config import config

logger = get_fast_domain_logger(__name__)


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


def mount_ai_app(
    app: Any,
    cfg: Any,
    external_auth: McpExternalAuthConfig | None = None,
) -> None:
    """Mount the auth-guarded MCP ASGI app at ``config.ai.mount_path``.

    ``external_auth`` is the bundle for this mount; ``setup_ai_feature`` passes
    ``config.ai.external_auth`` in. Without it only fast-domain admin tokens are
    accepted.

    A Starlette mount matches ``<path>/...`` only, so a request for exactly
    ``<path>`` would be answered with a ``307`` to ``<path>/``. The same guard is
    therefore also registered as a route for the exact path (every HTTP method).
    """
    mount_path = cfg.ai.mount_path
    # Starlette drops the trailing slash of a mount path; so do the checks below.
    exact_path = mount_path.rstrip("/")
    if _is_already_mounted(app, exact_path):
        return
    guard = AuthGuardASGIApp(handle_streamable_http, external_auth)
    app.mount(mount_path, guard)
    if exact_path:
        app.add_route(exact_path, guard, include_in_schema=False)
    logger.info("Mounted MCP server at %s", mount_path)


def validate_external_auth(cfg: Any, external_auth: McpExternalAuthConfig) -> None:
    """Fail startup when ``external_auth`` is misconfigured (every environment)."""
    problems = external_auth.validate(
        auth_issuer=cfg.auth.access_token_issuer,
        allow_http_loopback=not cfg.auth.is_production_env(cfg.exec_env),
    )
    if problems:
        raise RuntimeError(
            "Invalid config.ai.external_auth: " + "; ".join(problems) + "."
        )


def setup_ai_feature(app: Any, cfg: Any | None = None) -> None:
    """Register tools and mount the MCP app (idempotent)."""
    cfg = cfg or config
    cfg.validate_http_security()
    external_auth = cfg.ai.external_auth
    if external_auth is not None:
        validate_external_auth(cfg, external_auth)
    validate_mounts(cfg)
    register_ai_tools(cfg)
    mount_ai_app(app, cfg, external_auth)
    if external_auth is not None:
        register_metadata_route(app, external_auth)
    for mount in cfg.ai.mounts:
        mount_extra_app(app, mount)


@contextlib.asynccontextmanager
async def ai_lifespan(app: Any) -> AsyncIterator[None]:
    """App lifespan for the ai feature.

    Setup, then run the factory of every extra mount (before anything starts, so
    a failing factory is a plain ``RuntimeError``), then run the MCP session
    manager and the lifespan of every extra mount. They are left in reverse
    order on shutdown.
    """
    setup_ai_feature(app, config)
    built = build_extra_mounts(config)
    async with contextlib.AsyncExitStack() as stack:
        await stack.enter_async_context(mcp_session_lifespan(app))
        await start_extra_mounts(app, built, stack)
        yield


__all__ = [
    "ai_lifespan",
    "mount_ai_app",
    "mount_extra_app",
    "register_ai_tools",
    "setup_ai_feature",
    "validate_external_auth",
    "validate_mounts",
]
