"""MCP server construction and the streamable HTTP app of the default mount.

Only this module and ``stdio.py`` (the SDK's stdio transport) depend on the
``mcp`` library. It bridges the library-agnostic tool registry (``registry.py``)
to a low-level MCP ``Server`` and builds the in-process streamable HTTP ASGI app
and lifespan of the default mount (``create_default_mount``). The mount is
registered and started like an extra mount by ``fast_domain.ai.api.mounts``;
this module keeps no state between application starts.
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import inspect
import json
from decimal import Decimal
from typing import Any

import anyio
import jsonschema
import mcp.types as mcp_types
from mcp.server.context import ServerRequestContext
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


def _error_result(message: str) -> mcp_types.CallToolResult:
    """Build a tool error result carrying a single text content."""
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text=message)],
        is_error=True,
    )


async def _list_tools(
    ctx: ServerRequestContext[Any],
    params: mcp_types.PaginatedRequestParams | None,
) -> mcp_types.ListToolsResult:
    """Answer ``tools/list`` with every registered tool on a single page."""
    return mcp_types.ListToolsResult(
        tools=[
            mcp_types.Tool(
                name=definition.name,
                description=definition.description,
                input_schema=definition.input_schema,
            )
            for definition in get_registered_tools()
        ]
    )


async def _call_tool(
    ctx: ServerRequestContext[Any],
    params: mcp_types.CallToolRequestParams,
) -> mcp_types.CallToolResult:
    """Answer ``tools/call`` from the live tool registry.

    The 2.x SDK neither validates arguments against ``inputSchema`` nor turns a
    handler exception into an error result, so both happen here. That keeps the
    registry contract ("a tool handler receives the validated argument dict")
    and the error texts the same as the 1.x SDK produced.
    """
    definition = get_tool(params.name)
    if definition is None:
        return _error_result(f"Unknown tool: {params.name}")

    arguments = params.arguments or {}
    try:
        jsonschema.validate(instance=arguments, schema=definition.input_schema)
    except jsonschema.ValidationError as exc:
        return _error_result(f"Input validation error: {exc.message}")
    except Exception as exc:
        return _error_result(str(exc))

    try:
        handler = definition.handler
        if inspect.iscoroutinefunction(handler):
            result = await handler(arguments)
        else:
            # Offload sync handlers (blocking DB work) to a worker thread.
            result = await anyio.to_thread.run_sync(handler, arguments)
        result = _to_json_safe(result)
    except Exception as exc:
        return _error_result(str(exc))

    if not isinstance(result, dict):
        return _error_result(
            f"Unexpected return type from tool: {type(result).__name__}"
        )
    return mcp_types.CallToolResult(
        content=[
            mcp_types.TextContent(type="text", text=json.dumps(result, indent=2))
        ],
        structured_content=result,
        is_error=False,
    )


def build_mcp_server() -> Server:
    """Build a low-level MCP server whose handlers read the live tool registry."""
    return Server(
        MCP_SERVER_NAME,
        on_list_tools=_list_tools,
        on_call_tool=_call_tool,
    )


def _create_session_manager() -> StreamableHTTPSessionManager:
    """Create a stateless streamable-HTTP session manager for a fresh server."""
    return StreamableHTTPSessionManager(
        app=build_mcp_server(),
        json_response=True,
        stateless=True,
    )


def create_default_mount() -> tuple[Any, contextlib.AbstractAsyncContextManager[None]]:
    """Build the ASGI app and the lifespan of the default MCP mount.

    The pair has the shape that the ``app_factory`` of an extra mount returns.
    A StreamableHTTPSessionManager can only be ``run()`` once, so every
    application start calls this again and gets a fresh manager.
    """
    manager = _create_session_manager()
    return manager.handle_request, manager.run()


async def send_unavailable(send) -> None:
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
