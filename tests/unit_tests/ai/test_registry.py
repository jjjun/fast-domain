"""Unit tests for the ai tool registry and @mcp_tool decorator."""

from __future__ import annotations

import pytest

from fast_domain.ai.registry import (
    ToolDefinition,
    ToolImage,
    ToolResult,
    get_registered_tools,
    get_tool,
    mcp_tool,
)

pytestmark = pytest.mark.usefixtures("isolated_registry")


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


def test_a_tool_result_is_plain_data_without_the_mcp_library():
    import dataclasses

    image = ToolImage(data=b"bytes", mime_type="image/png")
    result = ToolResult(structured={"ok": True}, images=(image,))

    assert ToolResult(structured={}).images == ()
    assert image.caption is None
    assert result.images[0] is image
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.structured = {}


def test_the_registry_does_not_import_the_mcp_library():
    import subprocess
    import sys

    code = (
        "import sys; import fast_domain.ai.registry; "
        "sys.exit(any(name == 'mcp' or name.startswith('mcp.') for name in sys.modules))"
    )
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0
