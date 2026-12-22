"""Startup steps of the ai feature that do not depend on a transport.

The HTTP mount (``ai_lifespan`` in ``api/__init__.py``) and the stdio entry
point (``stdio.py``) both check the server settings and register the tools with
these functions. This module imports neither ``mcp`` nor Starlette or FastAPI,
so the stdio entry point does not load the HTTP wiring in ``fast_domain.ai.api``.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

from fast_domain import get_fast_domain_logger
from fast_domain.ai.config import server_settings_problems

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


def validate_server_settings(cfg: Any) -> None:
    """Fail startup when the default MCP server is misconfigured.

    ``config.ai.instructions``, ``config.ai.tool_result_text``,
    ``config.ai.tool_image_max_bytes`` and the shape of
    ``config.ai.server_factory``; the stdio entry point checks them too.
    """
    problems = server_settings_problems(cfg.ai)
    if problems:
        raise RuntimeError("Invalid config.ai: " + "; ".join(problems) + ".")


__all__ = ["register_ai_tools", "validate_server_settings"]
