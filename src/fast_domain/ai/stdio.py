"""Standalone stdio MCP entry point for local agent workflows."""

from __future__ import annotations

import anyio
from mcp.server.stdio import stdio_server

from fast_domain.ai.server import build_default_server
from fast_domain.ai.startup import register_ai_tools, validate_server_settings
from fast_domain.config import config


async def _run_stdio() -> None:
    """Run the server of the default mount over the SDK's stdio transport."""
    server = build_default_server()
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(),
        )


def main() -> None:
    """Console-script entry point for local MCP clients."""
    validate_server_settings(config)
    register_ai_tools(config)
    anyio.run(_run_stdio)


__all__ = ["main"]
