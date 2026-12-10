"""Helpers shared by the unit tests of the default MCP server.

``tests/unit_tests/ai/test_server_*.py`` and ``test_stdio.py`` import this module
after their ``pytest.importorskip("mcp")``. Like ``tests/fixtures/ai_http.py`` it
imports neither ``mcp`` nor ``fast_domain.ai.server`` (which does) at module level:
each helper imports what it needs when it is called.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any

import anyio
import pytest

if TYPE_CHECKING:
    from mcp import ClientSession
    from mcp.server.lowlevel import Server
    from mcp.types import InitializeResult

NO_ARGUMENTS = {"type": "object", "properties": {}}


@asynccontextmanager
async def connected_session(
    server: Server,
) -> AsyncIterator[tuple[ClientSession, InitializeResult]]:
    """A client session to ``server`` over memory streams, and its ``initialize()``.

    The server runs in a task group that is stopped when the block is left.
    """
    from mcp import ClientSession
    from mcp.shared.memory import create_client_server_memory_streams

    async with create_client_server_memory_streams() as (
        client_streams,
        server_streams,
    ):
        async with anyio.create_task_group() as task_group:
            task_group.start_soon(
                server.run,
                server_streams[0],
                server_streams[1],
                server.create_initialization_options(),
            )
            async with ClientSession(client_streams[0], client_streams[1]) as session:
                initialized = await session.initialize()
                yield session, initialized

            task_group.cancel_scope.cancel()


async def request(method: str, params: Any = None) -> Any:
    """Call the ``method`` handler of a fresh ``build_mcp_server()`` directly."""
    from fast_domain.ai.server import build_mcp_server

    entry = build_mcp_server().get_request_handler(method)
    return await entry.handler(None, params)


async def call(name: str, arguments: dict[str, Any] | None = None) -> Any:
    """Call the tool ``name`` through the ``tools/call`` handler."""
    import mcp.types as mcp_types

    params = mcp_types.CallToolRequestParams(name=name, arguments=arguments)
    return await request("tools/call", params)


def patch_run_sync_inline(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the server call a sync tool handler on the event loop thread."""

    async def run_sync_inline(func, *args, **kwargs):
        return func(*args)

    monkeypatch.setattr(
        "fast_domain.ai.server.anyio.to_thread.run_sync",
        run_sync_inline,
    )
