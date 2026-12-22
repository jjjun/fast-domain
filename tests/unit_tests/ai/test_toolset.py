"""Unit tests for what a ``Toolset`` accepts, and what it refuses at registration."""

from __future__ import annotations

import pytest

from fast_domain.ai import registry
from fast_domain.ai.registry import ToolAnnotations, ToolDefinition
from fast_domain.ai.toolset import Toolset, TypedTool
from tests.fixtures.ai_server import NO_ARGUMENTS

READ_ONLY = ToolAnnotations(read_only_hint=True)


def test_registering_returns_the_function_and_keeps_the_registration_order():
    toolset = Toolset("shop")

    @toolset.tool(
        "second_name",
        title="Handwritten",
        description="Text.",
        input_schema=NO_ARGUMENTS,
        meta={"k": 1},
        annotations=READ_ONLY,
    )
    def handwritten(arguments):
        return {"called": arguments}

    @toolset.tool(title="Typed")
    async def typed(shop: str) -> str:
        """The docstring."""
        return shop

    assert handwritten({}) == {"called": {}}
    assert list(toolset.tools) == ["second_name", "typed"]
    first, second = toolset.tools.values()
    assert isinstance(first, ToolDefinition)
    assert (first.title, first.description) == ("Handwritten", "Text.")
    assert (first.input_schema, first.meta) == (NO_ARGUMENTS, {"k": 1})
    assert (first.annotations, first.handler) == (READ_ONLY, handwritten)
    assert second == TypedTool(name="typed", function=typed, title="Typed")


def test_registering_leaves_the_registry_of_the_default_mount_alone(isolated_registry):
    toolset = Toolset("shop")
    toolset.tool("a", description="A.", input_schema=NO_ARGUMENTS)(lambda a: {})
    toolset.resource("ui://shop/view.html")(lambda: "")

    assert registry.get_registered_tools() == ()
    assert registry.get_registered_resources() == ()


def test_the_registered_definitions_are_read_only():
    toolset = Toolset("shop")

    with pytest.raises(TypeError):
        toolset.tools["a"] = None
    with pytest.raises(TypeError):
        toolset.resources["a"] = None


@pytest.mark.parametrize("input_schema", [None, NO_ARGUMENTS])
def test_a_second_tool_of_one_name_is_refused(input_schema):
    toolset = Toolset("shop")
    toolset.tool("find")(lambda: "")

    with pytest.raises(ValueError, match="toolset 'shop': two tools are named 'find'"):
        toolset.tool("find", description="Find.", input_schema=input_schema)(
            lambda arguments: {}
        )

    assert isinstance(toolset.tools["find"], TypedTool)


def test_a_second_resource_at_one_uri_is_refused():
    toolset = Toolset("shop")
    toolset.resource("ui://shop/view.html")(lambda: "")

    with pytest.raises(ValueError, match="'shop': two resources .*'ui://shop/view"):
        toolset.resource("ui://shop/view.html")(lambda: "")


@pytest.mark.parametrize("description", [None, "", "  "])
def test_a_handwritten_schema_needs_a_description(description):
    # The docstring is not used: the contract is the one of @mcp_tool.
    def find(arguments):
        """A docstring."""

    toolset = Toolset("shop")
    with pytest.raises(ValueError, match="tool 'find' has an input_schema and needs"):
        toolset.tool(description=description, input_schema=NO_ARGUMENTS)(find)


def test_a_function_without_a_name_needs_one():
    with pytest.raises(ValueError, match="toolset 'shop': .* needs a name"):
        Toolset("shop").tool()(lambda: "")


def test_the_decorators_need_their_parentheses():
    toolset = Toolset("shop")

    def find():
        return ""

    with pytest.raises(TypeError, match=r"use @toolset.tool\(\)"):
        toolset.tool(find)
    with pytest.raises(TypeError, match=r"use @toolset.resource\(uri\)"):
        toolset.resource(find)
    assert not toolset.tools


@pytest.mark.parametrize("input_schema", [None, NO_ARGUMENTS])
@pytest.mark.parametrize(
    "marks", [{}, {"title": "Find"}, {"annotations": READ_ONLY}], ids=str
)
def test_require_marks_refuses_a_tool_without_a_title_or_annotations(
    marks, input_schema
):
    toolset = Toolset("shop", require_marks=True)

    with pytest.raises(ValueError, match="'shop': tool 'find' needs a title and"):
        toolset.tool("find", description="Find.", input_schema=input_schema, **marks)(
            lambda arguments: {}
        )

    assert not toolset.tools
    toolset.tool("find", title="Find", annotations=READ_ONLY)(lambda: "")
    assert list(toolset.tools) == ["find"]


def test_a_typed_tool_takes_the_annotations_of_the_sdk_too():
    mcp_types = pytest.importorskip("mcp.types")
    toolset = Toolset("shop", require_marks=True)
    annotations = mcp_types.ToolAnnotations(read_only_hint=True)

    toolset.tool("typed", title="Typed", annotations=annotations)(lambda: "")

    assert toolset.tools["typed"].annotations is annotations
    with pytest.raises(TypeError):
        toolset.tool(
            "handwritten",
            description="Text.",
            input_schema=NO_ARGUMENTS,
            annotations=annotations,
        )(lambda arguments: {})


def test_other_annotations_and_an_empty_title_are_refused():
    pytest.importorskip("mcp")
    toolset = Toolset("shop")

    with pytest.raises(TypeError, match="tool 'find': annotations must be a"):
        toolset.tool("find", annotations={"readOnlyHint": True})(lambda: "")
    with pytest.raises(ValueError, match="tool 'find': title must be a non-empty"):
        toolset.tool("find", title=" ")(lambda: "")


@pytest.mark.parametrize("name", ["", " ", None])
def test_a_toolset_needs_a_name(name):
    with pytest.raises(ValueError, match="a toolset needs a non-empty name"):
        Toolset(name)


@pytest.mark.parametrize("connection", ["Client", list[str], object()])
def test_the_connection_must_be_a_class(connection):
    with pytest.raises(TypeError, match="toolset 'shop': connection must be a class"):
        Toolset("shop", connection=connection)


@pytest.mark.parametrize("shown", ["ValueError", int, BaseException, ValueError("x")])
def test_the_shown_errors_must_be_exception_types(shown):
    with pytest.raises(TypeError, match="toolset 'shop': shown_errors must be"):
        Toolset("shop", shown_errors=(shown,))


@pytest.mark.parametrize("shown", [ValueError, None], ids=str)
def test_the_shown_errors_must_be_several(shown):
    with pytest.raises(TypeError, match="'shop': shown_errors must be a list of"):
        Toolset("shop", shown_errors=shown)


@pytest.mark.parametrize("argument_errors", ["text", ValueError("x")])
def test_argument_errors_must_be_a_function(argument_errors):
    with pytest.raises(TypeError, match="'shop': argument_errors must be a function"):
        Toolset("shop", argument_errors=argument_errors)


@pytest.mark.parametrize(
    ("input_schema", "error", "expected"),
    [
        ("{}", TypeError, "a dict, got str"),
        ([], TypeError, "a dict, got list"),
        ({}, ValueError, 'a JSON Schema with "type": "object"'),
        ({"type": "string"}, ValueError, 'a JSON Schema with "type": "object"'),
        ({"properties": {}}, ValueError, 'a JSON Schema with "type": "object"'),
    ],
    ids=str,
)
def test_a_handwritten_schema_must_describe_an_object(input_schema, error, expected):
    toolset = Toolset("shop")

    with pytest.raises(error) as exc_info:
        toolset.tool("find", description="Find.", input_schema=input_schema)(
            lambda arguments: {}
        )

    assert str(exc_info.value) == (
        f"toolset 'shop': tool 'find': input_schema must be {expected}"
    )
    assert not toolset.tools


def test_the_meta_must_be_a_dict():
    toolset = Toolset("shop")

    for input_schema in (None, NO_ARGUMENTS):
        with pytest.raises(TypeError, match="'shop': tool 'find': meta must be a dict"):
            toolset.tool(
                "find", description="Find.", input_schema=input_schema, meta=["ui"]
            )(lambda arguments: {})
    with pytest.raises(TypeError, match="'shop': resource 'app://x': meta must be a"):
        toolset.resource("app://x", meta="ui")(lambda: "")

    assert not toolset.tools and not toolset.resources
