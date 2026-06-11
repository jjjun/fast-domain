"""MCP server construction and streamable HTTP ASGI app for the ai feature.

This is the only module that depends on the ``mcp`` library. It bridges the
library-agnostic tool registry (``registry.py``) to a low-level MCP ``Server``
and exposes it as an in-process streamable HTTP ASGI app that can be mounted on
the FastAPI application.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import inspect
import json
from decimal import Decimal
from typing import Any, AsyncIterator, Dict

import anyio
import mcp.types as mcp_types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

from fast_domain.ai.registry import get_registered_tools, get_tool

MCP_SERVER_NAME = "fast-domain-ai"


def _json_default(obj: Any) -> Any:
    """Coerce non-JSON-native values returned by tools into serializable forms.

    Tool handlers delegate to existing serializers such as ``TaskLog.to_dict()``,
    which return live ``datetime`` objects. The MCP SDK serializes tool results
    to JSON, so those must be reduced to JSON-native types here rather than in
    every tool (this also covers downstream tool packages uniformly).
    """
    if isinstance(obj, (_dt.datetime, _dt.date, _dt.time)):
        return obj.isoformat()
    if isinstance(obj, _dt.timedelta):
        return obj.total_seconds()
    if isinstance(obj, Decimal):
        return float(obj)
    return str(obj)


def _to_json_safe(result: Any) -> Any:
    """Round-trip a tool result so it contains only JSON-native types."""
    return json.loads(json.dumps(result, default=_json_default))

# The active session manager for the currently running app. It is created and
# torn down by ``mcp_session_lifespan`` because a StreamableHTTPSessionManager
# instance can only be ``run()`` once; a fresh app (e.g. each integration test)
# therefore gets a fresh manager.
_active_manager: StreamableHTTPSessionManager | None = None


def build_mcp_server() -> Server:
    """Build a low-level MCP server whose handlers read the live tool registry."""
    server: Server = Server(MCP_SERVER_NAME)

    @server.list_tools()
    async def _list_tools() -> list[mcp_types.Tool]:
        return [
            mcp_types.Tool(
                name=definition.name,
                description=definition.description,
                inputSchema=definition.input_schema,
            )
            for definition in get_registered_tools()
        ]

    @server.call_tool()
    async def _call_tool(name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        definition = get_tool(name)
        if definition is None:
            raise ValueError(f"Unknown tool: {name}")

        handler = definition.handler
        if inspect.iscoroutinefunction(handler):
            result = await handler(arguments)
        else:
            # Offload sync handlers (blocking DB work) to a worker thread.
            result = await anyio.to_thread.run_sync(handler, arguments)
        return _to_json_safe(result)

    return server


def _create_session_manager() -> StreamableHTTPSessionManager:
    """Create a stateless streamable-HTTP session manager for a fresh server."""
    return StreamableHTTPSessionManager(
        app=build_mcp_server(),
        json_response=True,
        stateless=True,
    )


async def handle_streamable_http(scope, receive, send) -> None:
    """ASGI entry point delegating to the active MCP session manager."""
    manager = _active_manager
    if manager is None:
        await _send_unavailable(send)
        return
    await manager.handle_request(scope, receive, send)


async def _send_unavailable(send) -> None:
    body = b'{"detail":"MCP server is not running"}'
    await send(
        {
            "type": "http.response.start",
            "status": 503,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


@contextlib.asynccontextmanager
async def mcp_session_lifespan(app: Any = None) -> AsyncIterator[None]:
    """Lifespan that owns the MCP session manager task group.

    Registered into the app lifecycle by ``load_lifecycle_hooks`` when
    ``config.ai.enable`` is true. Creates a fresh session manager, runs its task
    group for the app's lifetime, and tears it down on shutdown.
    """
    global _active_manager
    manager = _create_session_manager()
    _active_manager = manager
    try:
        async with manager.run():
            yield
    finally:
        _active_manager = None
