"""Typed tools and resources are answered on the wire as an ``MCPServer`` answers.

``fast_domain.ai.entry`` turns the results and the errors of the SDK's
``MCPServer`` into answers by itself, because the SDK does so in private methods.
These tests send the same requests to both and compare the raw answers, so that a
new version of the SDK that answers differently is noticed. One answer differs on
purpose: an entry refuses an argument that a tool does not have (``test_entry.py``).
"""

from __future__ import annotations

import json
import re

import pytest

# The ai feature requires the optional `ai` extra (mcp).
pytest.importorskip("mcp")

import mcp.types as mcp_types
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import (
    ResourceError,
    ResourceNotFoundError,
    ToolError,
)
from mcp.shared.exceptions import MCPError
from mcp.types.version import LATEST_MODERN_VERSION

from fast_domain.ai.entry import Part, build_entry
from fast_domain.ai.toolset import Toolset
from tests.fixtures.ai_wire import PROTOCOLS, sdk_mount, wire

SECRET = "login failed for host 10.0.0.9"
UI = {"ui": {"prefersBorder": False}}


def register(target):
    """Register the same tools and resources in an ``MCPServer`` or a ``Toolset``."""

    @target.tool(title="Add", meta={"ui": {"resourceUri": "ui://app/view.html"}})
    async def add(ctx: Context, a: int, b: int = 2) -> dict[str, int]:
        """Add two numbers."""
        return {"sum": a + b}

    @target.tool()
    def text(名前: str = "x") -> str:
        return 名前

    @target.tool()
    def whole_result() -> mcp_types.CallToolResult:
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text="hi")],
            structured_content={"k": 1},
            _meta={"m": 1},
        )

    @target.tool()
    def refuses() -> str:
        raise ToolError("the shop is closed")

    @target.tool()
    def crashes() -> str:
        raise RuntimeError(SECRET)

    @target.tool()
    def protocol_error() -> str:
        raise MCPError(-32001, "sign in first", {"k": 1})

    @target.tool()
    async def reads(ctx: Context, uri: str) -> str:
        [content] = await ctx.read_resource(uri)
        return str(content.content)

    @target.tool()
    async def asks(ctx: Context) -> str | mcp_types.InputRequiredResult:
        return mcp_types.InputRequiredResult(request_state=SECRET)

    @target.resource("ui://app/view.html", mime_type="text/html", title="View", meta=UI)
    def view() -> str:
        """The view."""
        return "<p>あ</p>"

    @target.resource("ui://app/view-{version}.html", mime_type="text/html", meta=UI)
    def earlier_view(version: str) -> str | mcp_types.InputRequiredResult:
        """An earlier version of the view."""
        if version == "gone":
            raise ResourceNotFoundError("no such version")
        if version == "refused":
            raise ResourceError("not this version")
        if version == "protocol":
            raise MCPError(-32001, "sign in first", {"k": 1})
        if version == "asks":
            return mcp_types.InputRequiredResult(request_state=SECRET)
        return f"view {version}"

    @target.resource("app://bytes", mime_type="image/png", meta=UI)
    def image() -> bytes:
        """Bytes."""
        return b"\x00\x01"

    @target.resource("app://crashes")
    def crashing() -> str:
        """It fails."""
        raise RuntimeError(SECRET)


def tool(name, **arguments):
    return "tools/call", {"name": name, "arguments": arguments}


def read(uri):
    return "resources/read", {"uri": uri}


# Each request, and what the answer must be about in both (as a check of the test).
REQUESTS = [
    (("tools/list", {}), "Add two numbers."),
    (("resources/list", {}), "The view."),
    (("resources/templates/list", {}), "An earlier version of the view."),
    (tool("add", a=1), '"structuredContent": {"sum": 3}'),
    (tool("add", a="1"), '"sum": 3'),
    (tool("text", 名前="あ"), '"text": "あ"'),
    (tool("whole_result"), '"m": 1'),
    (tool("refuses"), "Error executing tool refuses: the shop is closed"),
    (tool("crashes"), '"Error executing tool crashes"'),
    (tool("add", a="wrong"), "1 validation error"),
    (tool("add"), "1 validation error"),
    (tool("protocol_error"), '"code": -32001'),
    (tool("reads", uri="app://bytes"), "x00"),
    (tool("reads", uri="app://crashes"), "Error executing tool reads"),
    (tool("reads", uri="app://nowhere"), "Unknown resource: app://nowhere"),
    (tool("asks"), None),
    (tool("nowhere"), "Unknown tool: nowhere"),
    (read("ui://app/view.html"), "<p>あ</p>"),
    (read("ui://app/view-1.html"), "view 1"),
    (read("ui://app/view-gone.html"), "no such version"),
    (read("ui://app/view-refused.html"), "not this version"),
    (read("ui://app/view-protocol.html"), '"code": -32001'),
    (read("ui://app/view-asks.html"), None),
    (read("app://bytes"), '"blob": "AAE="'),
    (read("app://crashes"), "Error reading resource app://crashes"),
    (read("app://nowhere"), "Unknown resource: app://nowhere"),
]


@pytest.mark.parametrize("protocol", PROTOCOLS)
async def test_an_entry_answers_as_an_mcpserver_does(protocol):
    sdk, toolset = MCPServer("shop"), Toolset("shop")
    register(sdk)
    register(toolset)

    async with (
        wire(*sdk_mount(sdk)) as theirs,
        wire(*build_entry("shop", [Part(toolset)])) as ours,
    ):
        for (method, params), expected in REQUESTS:
            answers = []
            for server in (theirs, ours):
                status, body = await server.post(protocol, method, params)
                text = json.dumps(body, ensure_ascii=False, sort_keys=True)
                assert SECRET not in text, (method, params)
                # The state is sealed with a key of each server.
                sealed = r'"requestState": "v1\.[^"]+"'
                answers.append((status, re.sub(sealed, '"requestState": "…"', text)))

            assert answers[1] == answers[0], (method, params)
            if expected is not None:
                assert expected in answers[0][1], (method, params)
            elif protocol == LATEST_MODERN_VERSION:
                assert '"requestState": "…"' in answers[0][1], (method, params)
