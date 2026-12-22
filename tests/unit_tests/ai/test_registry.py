"""Unit tests for the ai tool registry and @mcp_tool decorator."""

from __future__ import annotations

import pytest

from fast_domain.ai.registry import (
    ToolAnnotations,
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


def test_the_title_and_the_annotations_are_kept_in_the_definition():
    reads_only = ToolAnnotations(read_only_hint=True, open_world_hint=False)

    @mcp_tool(
        name="titled",
        description="d",
        input_schema={"type": "object"},
        title="A titled tool",
        annotations=reads_only,
    )
    def handler(arguments):
        return {}

    definition = get_tool("titled")
    assert definition.title == "A titled tool"
    assert definition.annotations is reads_only


def test_a_tool_without_a_title_and_annotations_has_none():
    @mcp_tool(name="plain", description="d", input_schema={"type": "object"})
    def handler(arguments):
        return {}

    definition = get_tool("plain")
    assert definition.title is None
    assert definition.annotations is None


def test_the_positional_order_of_a_tool_definition_is_kept():
    def handler(arguments):
        return {}

    definition = ToolDefinition("plain", "d", {"type": "object"}, handler, {"k": 1})

    assert definition.meta == {"k": 1}
    assert definition.title is None
    assert definition.annotations is None
    # The title and the annotations are named, never the sixth and seventh values.
    with pytest.raises(TypeError):
        ToolDefinition("plain", "d", {"type": "object"}, handler, None, "Plain")


def test_the_hints_are_named_never_positional():
    with pytest.raises(TypeError):
        ToolAnnotations(True, False)


def test_only_the_read_only_hint_is_required():
    import dataclasses

    annotations = ToolAnnotations(read_only_hint=False)

    assert dataclasses.asdict(annotations) == {
        "read_only_hint": False,
        "destructive_hint": None,
        "idempotent_hint": None,
        "open_world_hint": None,
    }
    with pytest.raises(dataclasses.FrozenInstanceError):
        annotations.read_only_hint = True


@pytest.mark.parametrize(
    "hints",
    [
        {},
        {"destructive_hint": False},
        {"read_only": True},
        {"read_only_hint": True, "readOnlyHint": True},
    ],
)
def test_a_missing_or_unknown_hint_is_refused(hints):
    with pytest.raises(TypeError):
        ToolAnnotations(**hints)


@pytest.mark.parametrize(
    ("hints", "message"),
    [
        (
            {"read_only_hint": None},
            "ToolAnnotations.read_only_hint must be a bool, got NoneType",
        ),
        (
            {"read_only_hint": "yes"},
            "ToolAnnotations.read_only_hint must be a bool, got str",
        ),
        (
            {"read_only_hint": 1},
            "ToolAnnotations.read_only_hint must be a bool, got int",
        ),
        (
            {"read_only_hint": False, "destructive_hint": "no"},
            "ToolAnnotations.destructive_hint must be a bool or None, got str",
        ),
        (
            {"read_only_hint": False, "idempotent_hint": 0},
            "ToolAnnotations.idempotent_hint must be a bool or None, got int",
        ),
        (
            {"read_only_hint": True, "open_world_hint": "no"},
            "ToolAnnotations.open_world_hint must be a bool or None, got str",
        ),
    ],
)
def test_a_hint_that_is_not_a_bool_is_refused(hints, message):
    with pytest.raises(TypeError) as refused:
        ToolAnnotations(**hints)

    assert str(refused.value) == message


def test_a_read_only_tool_cannot_be_destructive():
    with pytest.raises(ValueError) as refused:
        ToolAnnotations(read_only_hint=True, destructive_hint=True)

    assert str(refused.value) == (
        "ToolAnnotations: read_only_hint=True contradicts destructive_hint=True"
    )


@pytest.mark.parametrize("idempotent", [True, False])
def test_a_read_only_tool_may_carry_the_idempotent_hint(idempotent):
    # The hint has no meaning on a read-only tool, and it does no harm there.
    annotations = ToolAnnotations(read_only_hint=True, idempotent_hint=idempotent)

    assert annotations.idempotent_hint is idempotent


_TITLE_MESSAGE = "MCP tool 'bad': title must be a non-empty string or None"
_ANNOTATIONS_MESSAGE = (
    "MCP tool 'bad': annotations must be a "
    "fast_domain.ai.registry.ToolAnnotations or None, got dict"
)


@pytest.mark.parametrize("through", ["decorator", "definition"])
@pytest.mark.parametrize(
    ("options", "error", "message"),
    [
        ({"title": ""}, ValueError, _TITLE_MESSAGE),
        ({"title": "  "}, ValueError, _TITLE_MESSAGE),
        ({"title": 7}, ValueError, _TITLE_MESSAGE),
        (
            {"annotations": {"readOnlyHint": True}},
            TypeError,
            _ANNOTATIONS_MESSAGE,
        ),
    ],
)
def test_a_bad_title_or_annotations_is_refused_before_registration(
    through, options, error, message
):
    def handler(arguments):
        return {}

    tool = {"name": "bad", "description": "d", "input_schema": {"type": "object"}}
    with pytest.raises(error) as refused:
        if through == "decorator":
            mcp_tool(**tool, **options)(handler)
        else:
            ToolDefinition(**tool, handler=handler, **options)

    assert str(refused.value) == message
    assert get_tool("bad") is None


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
