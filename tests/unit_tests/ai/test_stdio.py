"""Unit tests for the standalone stdio MCP entry point."""

from __future__ import annotations

import json
from importlib import import_module, reload

import anyio
import pytest

# The ai feature requires the optional `ai` extra (mcp). Skip the whole module
# when it is not installed so full-suite collection stays green in a dev
# checkout without the extra. Install with: uv sync --extra ai
pytest.importorskip("mcp")

from mcp import ClientSession
from mcp.shared.memory import create_client_server_memory_streams

from fast_domain.ai import registry
from fast_domain.ai.api import register_ai_tools
from fast_domain.ai.registry import clear_registry, mcp_tool
from fast_domain.ai.server import build_mcp_server
from fast_domain.config import config


@pytest.fixture(autouse=True)
def isolated_registry():
    """Snapshot and restore the module-level registry around each test."""
    saved = dict(registry._REGISTRY)
    clear_registry()
    try:
        yield
    finally:
        registry._REGISTRY.clear()
        registry._REGISTRY.update(saved)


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

    assert result.isError is False
    assert result.structuredContent == {"ok": True, "arguments": {"value": 1}}
    assert json.loads(result.content[0].text) == result.structuredContent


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

    assert result.isError is False
    payload = json.loads(result.content[0].text)
    assert payload == {
        "created_at": moment.isoformat(),
        "items": [{"updated_at": moment.isoformat()}],
    }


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
