"""Unit tests for the standalone stdio MCP entry point."""

from __future__ import annotations

import json
from importlib import import_module, reload

import anyio
import pytest

# The ai feature requires the optional `ai` extra (mcp). Skip the whole module
# when it is not installed so full-suite collection stays green in a dev
# checkout without the extra.
pytest.importorskip("mcp")

from mcp import ClientSession
from mcp.shared.memory import create_client_server_memory_streams

from fast_domain.ai.api import register_ai_tools
from fast_domain.ai.registry import mcp_tool
from fast_domain.ai.server import build_mcp_server
from fast_domain.config import config

pytestmark = pytest.mark.usefixtures("isolated_registry")


async def test_memory_transport_lists_builtin_task_log_tools():
    register_ai_tools(config)
    reload(import_module("fast_domain.ai.tools.task_logs"))
    server = build_mcp_server()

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
                await session.initialize()
                result = await session.list_tools()

            task_group.cancel_scope.cancel()

    names = {tool.name for tool in result.tools}
    assert {
        "list_task_logs",
        "get_task_log",
        "summarize_task_log_failures",
        "list_task_health",
    }.issubset(names)


async def test_memory_transport_calls_registered_sync_tool(monkeypatch):
    async def run_sync_inline(func, *args, **kwargs):
        return func(*args)

    monkeypatch.setattr(
        "fast_domain.ai.server.anyio.to_thread.run_sync",
        run_sync_inline,
    )

    @mcp_tool(
        name="fake_sync_tool",
        description="A fake sync tool.",
        input_schema={
            "type": "object",
            "properties": {"value": {"type": "integer"}},
            "additionalProperties": False,
        },
    )
    def fake_sync_tool(arguments):
        return {"ok": True, "arguments": arguments}

    server = build_mcp_server()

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
                await session.initialize()
                result = await session.call_tool("fake_sync_tool", {"value": 1})

            task_group.cancel_scope.cancel()

    assert result.is_error is False
    assert result.structured_content == {"ok": True, "arguments": {"value": 1}}
    assert json.loads(result.content[0].text) == result.structured_content


async def test_memory_transport_serializes_datetime_tool_result(monkeypatch):
    async def run_sync_inline(func, *args, **kwargs):
        return func(*args)

    monkeypatch.setattr(
        "fast_domain.ai.server.anyio.to_thread.run_sync",
        run_sync_inline,
    )

    from datetime import datetime, timezone

    moment = datetime(2026, 6, 11, 9, 30, tzinfo=timezone.utc)

    @mcp_tool(
        name="datetime_tool",
        description="Returns a datetime like TaskLog.to_dict() does.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
    )
    def datetime_tool(arguments):
        return {"created_at": moment, "items": [{"updated_at": moment}]}

    server = build_mcp_server()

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
                await session.initialize()
                result = await session.call_tool("datetime_tool", {})

            task_group.cancel_scope.cancel()

    assert result.is_error is False
    payload = json.loads(result.content[0].text)
    assert payload == {
        "created_at": moment.isoformat(),
        "items": [{"updated_at": moment.isoformat()}],
    }


async def test_run_stdio_serves_the_shared_server_over_the_stdio_streams(monkeypatch):
    from contextlib import asynccontextmanager

    from fast_domain.ai import stdio

    @mcp_tool(
        name="stdio_probe_tool",
        description="A tool served over the stdio streams.",
        input_schema={"type": "object", "properties": {}},
    )
    def stdio_probe_tool(arguments):
        return {"served": "stdio"}

    async with create_client_server_memory_streams() as (
        client_streams,
        server_streams,
    ):

        @asynccontextmanager
        async def fake_stdio_server():
            yield server_streams

        monkeypatch.setattr(stdio, "stdio_server", fake_stdio_server)

        async with anyio.create_task_group() as task_group:
            task_group.start_soon(stdio._run_stdio)
            async with ClientSession(client_streams[0], client_streams[1]) as session:
                init = await session.initialize()
                listing = await session.list_tools()
                result = await session.call_tool("stdio_probe_tool", {})

            task_group.cancel_scope.cancel()

    assert init.server_info.name == "fast-domain-ai"
    assert [tool.name for tool in listing.tools] == ["stdio_probe_tool"]
    assert result.is_error is False
    assert result.structured_content == {"served": "stdio"}


def test_main_registers_tools_before_starting_stdio(monkeypatch):
    from fast_domain.ai import stdio

    calls: list[tuple[str, object]] = []

    def fake_register_ai_tools(cfg):
        calls.append(("register", cfg))

    def fake_anyio_run(target):
        calls.append(("run", target))

    monkeypatch.setattr(stdio, "register_ai_tools", fake_register_ai_tools)
    monkeypatch.setattr(stdio.anyio, "run", fake_anyio_run)

    stdio.main()

    assert calls == [
        ("register", stdio.config),
        ("run", stdio._run_stdio),
    ]


async def test_memory_transport_returns_the_images_of_a_tool_result():
    import base64

    from fast_domain.ai.registry import ToolImage, ToolResult

    png = b"made-up png bytes"

    @mcp_tool(
        name="image_probe_tool",
        description="Returns an image next to its dict.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
    )
    async def image_probe_tool(arguments):
        return ToolResult(
            structured={"count": 1},
            images=(ToolImage(data=png, mime_type="image/png", caption="1. front"),),
        )

    server = build_mcp_server()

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
                await session.initialize()
                result = await session.call_tool("image_probe_tool", {})

            task_group.cancel_scope.cancel()

    assert result.is_error is False
    assert result.structured_content == {"count": 1}
    text, caption, image = result.content
    assert json.loads(text.text) == {"count": 1}
    assert caption.text == "1. front"
    assert (image.type, image.mime_type) == ("image", "image/png")
    assert base64.b64decode(image.data) == png


@pytest.mark.parametrize(
    ("name", "value"),
    [("tool_result_text", "pretty"), ("tool_image_max_bytes", "1048576")],
)
def test_main_checks_the_server_settings_before_registering_tools(
    monkeypatch, name, value
):
    from fast_domain.ai import stdio

    calls: list[str] = []
    monkeypatch.setattr(stdio.config.ai, name, value)
    monkeypatch.setattr(stdio, "register_ai_tools", lambda cfg: calls.append("register"))
    monkeypatch.setattr(stdio.anyio, "run", lambda target: calls.append("run"))

    with pytest.raises(RuntimeError, match="Invalid config.ai: " + name):
        stdio.main()

    assert calls == []


async def test_memory_transport_hands_out_the_configured_instructions(monkeypatch):
    from fast_domain.config import config

    monkeypatch.setattr(config.ai, "instructions", "Answer from the tools only.")
    server = build_mcp_server()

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

            task_group.cancel_scope.cancel()

    assert initialized.instructions == "Answer from the tools only."


async def test_memory_transport_lists_and_reads_a_view():
    from fast_domain.ai.registry import MCP_APP_MIME_TYPE, mcp_resource

    @mcp_resource(
        "ui://example/photo.html",
        name="photo_view",
        mime_type=MCP_APP_MIME_TYPE,
        meta={"ui": {"prefersBorder": False}},
    )
    def photo_view():
        return "<p>photo</p>"

    server = build_mcp_server()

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
                listed = await session.list_resources()
                read = await session.read_resource("ui://example/photo.html")

            task_group.cancel_scope.cancel()

    assert initialized.capabilities.resources is not None
    assert [str(resource.uri) for resource in listed.resources] == [
        "ui://example/photo.html"
    ]
    [content] = read.contents
    assert (content.text, content.mime_type, content.meta) == (
        "<p>photo</p>",
        MCP_APP_MIME_TYPE,
        {"ui": {"prefersBorder": False}},
    )
