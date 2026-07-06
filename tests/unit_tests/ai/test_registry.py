"""Unit tests for the ai tool registry and @mcp_tool decorator."""

from __future__ import annotations

import pytest

from fast_domain.ai import registry
from fast_domain.ai.registry import (
    ToolDefinition,
    clear_registry,
    get_registered_tools,
    get_tool,
    mcp_tool,
)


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


def test_mcp_tool_yields_tool_definition_with_expected_fields():
    schema = {"type": "object", "properties": {"x": {"type": "integer"}}}

    @mcp_tool(name="sample", description="A sample tool", input_schema=schema)
    def handler(arguments):
        return {"x": arguments.get("x")}

    definition = get_tool("sample")
    assert isinstance(definition, ToolDefinition)
    assert definition.name == "sample"
    assert definition.description == "A sample tool"
    assert definition.input_schema == schema
    assert definition.handler is handler


def test_decorator_returns_callable_handler_unchanged():
    @mcp_tool(name="callme", description="d", input_schema={"type": "object"})
    def handler(arguments):
        return {"called": True}

    # The decorated function stays directly callable for unit testing.
    assert handler({}) == {"called": True}


def test_registration_is_idempotent_by_name():
    schema = {"type": "object"}

    @mcp_tool(name="dup", description="first", input_schema=schema)
    def first(arguments):
        return {"v": 1}

    @mcp_tool(name="dup", description="second", input_schema=schema)
    def second(arguments):
        return {"v": 2}

    tools = [t for t in get_registered_tools() if t.name == "dup"]
    assert len(tools) == 1
    assert get_tool("dup").description == "second"
    assert get_tool("dup").handler is second


def test_importing_tool_package_twice_does_not_duplicate():
    import importlib

    import fast_domain.ai.tools.task_logs as task_logs

    importlib.reload(task_logs)
    names = [t.name for t in get_registered_tools()]
    assert names.count("list_task_logs") == 1
    assert names.count("get_task_log") == 1
    assert names.count("summarize_task_log_failures") == 1
    assert names.count("list_task_health") == 1
