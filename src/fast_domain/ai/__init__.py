"""ai feature: in-process MCP server for registered tools, over HTTP and stdio.

See ``docs/guides/ai/README.md`` for configuration and the
``config.ai.tool_packages`` extension point used by downstream repositories.
"""

from fast_domain.ai.principal import McpPrincipal, get_mcp_principal

__all__ = ["McpPrincipal", "get_mcp_principal"]
