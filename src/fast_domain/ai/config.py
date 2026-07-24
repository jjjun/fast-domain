"""Configuration for the ai (in-process MCP server) feature."""

from __future__ import annotations

from dataclasses import dataclass, field

from basekit.discovery import normalize_paths


@dataclass
class AiConfig:
    """Feature settings for fast_domain.ai.

    The ai feature mounts an in-process MCP server on the FastAPI application as
    an ASGI sub-app. It is disabled by default. Downstream repositories (mine-py)
    add their own MCP tools by listing tool packages in ``tool_packages``; the
    feature imports each package at setup time so their ``@mcp_tool`` decorators
    register as a side effect.
    """

    enable: bool = field(default=False)
    router_path: str = field(default="fast_domain.ai.api")
    mount_path: str = field(default="/mcp")
    tool_packages: list[str] = field(default_factory=list)
    expose_builtin_task_log_tools: bool = field(default=True)
    expose_builtin_error_log_tools: bool = field(default=True)

    def get_tool_packages(self) -> list[str]:
        return normalize_paths(self.tool_packages)
