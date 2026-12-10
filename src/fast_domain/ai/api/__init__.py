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
5. Validate ``config.ai.mounts`` (``api/mount_validation.py``) and register each
   extra mount behind its own guard (``api/mounts.py``). The mount's
   ``app_factory`` runs at startup, in ``ai_lifespan``.

The default mount is registered and started by the same functions as the extra
mounts (``register_mount`` and ``start_mount`` in ``api/mounts.py``). Its app
and lifespan come from ``server.create_default_mount``, which builds a fresh
session manager at every start. The lifespans of the extra mounts are entered
after the default mount's and left in reverse order.
"""

from __future__ import annotations

import contextlib
from importlib import import_module
from typing import Any, AsyncIterator

from fast_domain import get_fast_domain_logger
from fast_domain.ai.api.mount_validation import validate_mounts
from fast_domain.ai.api.mounts import (
    build_extra_mounts,
    is_mount_registered,
    mount_extra_app,
    register_mount,
    start_extra_mounts,
    start_mount,
)
from fast_domain.ai.api.protected_resource import register_metadata_route
from fast_domain.ai.config import (
    McpExternalAuthConfig,
    external_auth_problems,
    server_settings_problems,
)
from fast_domain.ai.principal import DEFAULT_MOUNT_NAME
from fast_domain.ai.server import create_default_mount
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
    if is_mount_registered(app, DEFAULT_MOUNT_NAME):
        return
    mount_path = cfg.ai.mount_path
    register_mount(app, DEFAULT_MOUNT_NAME, mount_path, external_auth, mount_name=None)
    logger.info("Mounted MCP server at %s", mount_path)


def validate_external_auth(cfg: Any, external_auth: McpExternalAuthConfig) -> None:
    """Fail startup when ``external_auth`` is misconfigured (every environment)."""
    problems = external_auth_problems(cfg, external_auth)
    if problems:
        raise RuntimeError(
            "Invalid config.ai.external_auth: " + "; ".join(problems) + "."
        )


def validate_server_settings(cfg: Any) -> None:
    """Fail startup when the default MCP server is misconfigured.

    ``config.ai.instructions``, ``config.ai.tool_result_text`` and
    ``config.ai.tool_image_max_bytes``; the stdio entry point checks them too.
    """
    problems = server_settings_problems(cfg.ai)
    if problems:
        raise RuntimeError("Invalid config.ai: " + "; ".join(problems) + ".")


def setup_ai_feature(app: Any, cfg: Any | None = None) -> None:
    """Register tools and mount the MCP app (idempotent)."""
    cfg = cfg or config
    cfg.validate_http_security()
    validate_server_settings(cfg)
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
    a failing factory is a plain ``RuntimeError``), then start the default mount
    and every extra mount. They are left in reverse order on shutdown, the
    default mount last. Every start builds a fresh session manager for the
    default mount, so a second start of the same app works.
    """
    setup_ai_feature(app, config)
    built = build_extra_mounts(config)
    async with contextlib.AsyncExitStack() as stack:
        asgi_app, lifespan = create_default_mount()
        await start_mount(app, DEFAULT_MOUNT_NAME, asgi_app, lifespan, stack)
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
    "validate_server_settings",
]
