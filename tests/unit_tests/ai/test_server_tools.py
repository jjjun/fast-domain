"""Unit tests for the tool handlers the MCP server builds from the registry.

The 2.x SDK does not validate arguments or turn exceptions into error results, so
``fast_domain.ai.server`` does, with the texts the 1.x SDK produced. The handlers
are called the way the SDK calls them: ``handler(ctx, params)``.
"""

from __future__ import annotations

import base64
import json
import threading
from datetime import datetime, timezone

import jsonschema
import pytest

# The ai feature requires the optional `ai` extra (mcp). Skip the whole module
# when it is not installed so full-suite collection stays green in a dev
# checkout without the extra.
pytest.importorskip("mcp")

import mcp.types as mcp_types

from fast_domain.ai.registry import ToolAnnotations, ToolImage, ToolResult, mcp_tool
from fast_domain.ai.server import MCP_SERVER_NAME, build_mcp_server
from tests.fixtures.ai_server import NO_ARGUMENTS, call, request

pytestmark = pytest.mark.usefixtures("isolated_registry")

_OBJECT_SCHEMA = {
    "type": "object",
    "properties": {"value": {"type": "integer"}},
    "required": ["value"],
    "additionalProperties": False,
}


def _text(result) -> str:
    [content] = result.content
    assert content.type == "text"
    return content.text


def test_the_server_keeps_its_name():
    assert build_mcp_server().name == MCP_SERVER_NAME == "fast-domain-ai"


async def test_tools_list_returns_every_registered_tool_on_one_page():
    @mcp_tool(name="first_tool", description="First.", input_schema=_OBJECT_SCHEMA)
    def first_tool(arguments):
        return {}

    @mcp_tool(
        name="second_tool",
        description="Second.",
        input_schema={"type": "object", "properties": {}},
    )
    async def second_tool(arguments):
        return {}

    result = await request("tools/list", mcp_types.PaginatedRequestParams())

    assert [tool.name for tool in result.tools] == ["first_tool", "second_tool"]
    assert [tool.description for tool in result.tools] == ["First.", "Second."]
    assert result.tools[0].input_schema == _OBJECT_SCHEMA
    assert result.next_cursor is None


async def test_tools_list_of_an_empty_registry_is_empty():
    result = await request("tools/list")

    assert result.tools == []


async def _listed_tool(**options) -> dict:
    """The JSON of one tool in ``tools/list``, registered with ``options``."""

    @mcp_tool(
        name="listed_tool", description="Listed.", input_schema=NO_ARGUMENTS, **options
    )
    def listed_tool(arguments):
        return {}

    [tool] = (await request("tools/list")).tools
    return tool.model_dump(by_alias=True, exclude_none=True)


async def test_tools_list_carries_the_title_and_the_annotations():
    tool = await _listed_tool(
        title="A listed tool",
        annotations=ToolAnnotations(
            read_only_hint=True, destructive_hint=False, open_world_hint=False
        ),
    )

    assert tool == {
        "name": "listed_tool",
        "title": "A listed tool",
        "description": "Listed.",
        "inputSchema": NO_ARGUMENTS,
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "openWorldHint": False,
        },
    }


@pytest.mark.parametrize(
    ("annotations", "expected"),
    [
        (ToolAnnotations(read_only_hint=False), {"readOnlyHint": False}),
        (
            ToolAnnotations(
                read_only_hint=False,
                destructive_hint=True,
                idempotent_hint=True,
                open_world_hint=True,
            ),
            {
                "readOnlyHint": False,
                "destructiveHint": True,
                "idempotentHint": True,
                "openWorldHint": True,
            },
        ),
    ],
)
async def test_tools_list_carries_only_the_hints_that_are_set(annotations, expected):
    tool = await _listed_tool(annotations=annotations)

    assert tool["annotations"] == expected
    assert "title" not in tool


async def test_a_tool_without_a_title_and_annotations_is_listed_as_before():
    assert await _listed_tool() == {
        "name": "listed_tool",
        "description": "Listed.",
        "inputSchema": NO_ARGUMENTS,
    }


async def test_the_annotations_type_of_the_sdk_is_refused():
    with pytest.raises(TypeError, match="fast_domain.ai.registry.ToolAnnotations"):
        await _listed_tool(annotations=mcp_types.ToolAnnotations(read_only_hint=True))


async def test_an_unknown_tool_is_an_error_result():
    result = await call("no_such_tool", {})

    assert result.is_error is True
    assert _text(result) == "Unknown tool: no_such_tool"
    assert result.structured_content is None


async def test_missing_arguments_reach_the_handler_as_an_empty_dict():
    received = []

    @mcp_tool(
        name="no_args_tool",
        description="Takes no arguments.",
        input_schema={"type": "object", "properties": {}},
    )
    def no_args_tool(arguments):
        received.append(arguments)
        return {"ok": True}

    result = await call("no_args_tool", None)

    assert received == [{}]
    assert result.is_error is False
    assert result.structured_content == {"ok": True}


async def test_missing_arguments_are_validated_as_an_empty_dict():
    calls = []

    @mcp_tool(name="needs_value", description="Needs one.", input_schema=_OBJECT_SCHEMA)
    def needs_value(arguments):
        calls.append(arguments)
        return {}

    result = await call("needs_value", None)

    assert result.is_error is True
    assert _text(result) == "Input validation error: 'value' is a required property"
    assert calls == []


async def test_arguments_that_fail_the_schema_are_an_error_result_without_a_call():
    calls = []

    @mcp_tool(name="typed_tool", description="Typed.", input_schema=_OBJECT_SCHEMA)
    def typed_tool(arguments):
        calls.append(arguments)
        return {}

    result = await call("typed_tool", {"value": "x"})

    assert result.is_error is True
    assert _text(result) == "Input validation error: 'x' is not of type 'integer'"
    assert calls == []


async def test_a_sync_handler_exception_is_its_message_as_an_error_result():
    @mcp_tool(
        name="sync_boom",
        description="Raises.",
        input_schema={"type": "object", "properties": {}},
    )
    def sync_boom(arguments):
        raise RuntimeError("sync boom")

    result = await call("sync_boom", {})

    assert result.is_error is True
    assert _text(result) == "sync boom"


async def test_an_async_handler_exception_is_its_message_as_an_error_result():
    @mcp_tool(
        name="async_boom",
        description="Raises.",
        input_schema={"type": "object", "properties": {}},
    )
    async def async_boom(arguments):
        raise ValueError("async boom")

    result = await call("async_boom", {})

    assert result.is_error is True
    assert _text(result) == "async boom"


async def test_an_invalid_input_schema_is_an_error_result_with_the_schema_message():
    schema = {"type": "object", "properties": 5}
    with pytest.raises(jsonschema.SchemaError) as expected:
        jsonschema.validate(instance={}, schema=schema)

    @mcp_tool(name="bad_schema_tool", description="Bad.", input_schema=schema)
    def bad_schema_tool(arguments):
        return {}

    result = await call("bad_schema_tool", {})

    assert result.is_error is True
    assert _text(result) == str(expected.value)


async def test_a_dict_result_is_structured_content_and_indented_json_text():
    @mcp_tool(name="dict_tool", description="Dict.", input_schema=_OBJECT_SCHEMA)
    def dict_tool(arguments):
        return {"ok": True, "arguments": arguments, "name": "あ"}

    result = await call("dict_tool", {"value": 1})

    expected = {"ok": True, "arguments": {"value": 1}, "name": "あ"}
    assert result.is_error is False
    assert result.structured_content == expected
    assert _text(result) == json.dumps(expected, indent=2)
    assert "\n  " in _text(result)


async def test_a_result_with_non_json_values_goes_through_the_json_safe_round_trip():
    moment = datetime(2026, 6, 11, 9, 30, tzinfo=timezone.utc)

    @mcp_tool(
        name="moment_tool",
        description="Datetime.",
        input_schema={"type": "object", "properties": {}},
    )
    def moment_tool(arguments):
        return {"created_at": moment, "items": [{"updated_at": moment}]}

    result = await call("moment_tool", {})

    expected = {
        "created_at": moment.isoformat(),
        "items": [{"updated_at": moment.isoformat()}],
    }
    assert result.is_error is False
    assert result.structured_content == expected
    assert json.loads(_text(result)) == expected


@pytest.mark.parametrize(
    ("value", "type_name"),
    [([1, 2], "list"), ("text", "str"), (7, "int"), (None, "NoneType")],
)
async def test_a_result_that_is_not_a_dict_is_an_error_result(value, type_name):
    @mcp_tool(
        name="odd_tool",
        description="Odd.",
        input_schema={"type": "object", "properties": {}},
    )
    def odd_tool(arguments):
        return value

    result = await call("odd_tool", {})

    assert result.is_error is True
    assert _text(result) == f"Unexpected return type from tool: {type_name}"
    assert result.structured_content is None


async def test_a_sync_handler_runs_in_a_worker_thread():
    threads = {}

    @mcp_tool(
        name="sync_thread_tool",
        description="Reports its thread.",
        input_schema={"type": "object", "properties": {}},
    )
    def sync_thread_tool(arguments):
        threads["handler"] = threading.get_ident()
        return {}

    result = await call("sync_thread_tool", {})

    assert result.is_error is False
    assert threads["handler"] != threading.get_ident()


async def test_an_async_handler_is_awaited_on_the_event_loop_thread():
    threads = {}

    @mcp_tool(
        name="async_thread_tool",
        description="Reports its thread.",
        input_schema={"type": "object", "properties": {}},
    )
    async def async_thread_tool(arguments):
        threads["handler"] = threading.get_ident()
        return {"awaited": True}

    result = await call("async_thread_tool", {})

    assert result.is_error is False
    assert result.structured_content == {"awaited": True}
    assert threads["handler"] == threading.get_ident()


# --- results with images ---------------------------------------------------------------

_JPEG = b"\xff\xd8\xff\xe0 made-up jpeg bytes"
_PNG = b"\x89PNG\r\n\x1a\n made-up png bytes"


def _image_tool(result):
    @mcp_tool(name="image_tool", description="Images.", input_schema=NO_ARGUMENTS)
    def image_tool(arguments):
        return result

    return image_tool


async def test_a_tool_result_without_images_answers_as_its_dict_does():
    _image_tool(ToolResult(structured={"ok": True, "name": "あ"}))

    result = await call("image_tool", {})

    expected = {"ok": True, "name": "あ"}
    assert result.is_error is False
    assert result.structured_content == expected
    assert _text(result) == json.dumps(expected, indent=2)


async def test_images_follow_the_json_text_each_after_its_caption():
    _image_tool(
        ToolResult(
            structured={"count": 2},
            images=(
                ToolImage(data=_JPEG, mime_type="image/jpeg", caption="1. front"),
                ToolImage(data=_PNG, mime_type="image/png"),
            ),
        )
    )

    result = await call("image_tool", {})

    assert result.is_error is False
    assert result.structured_content == {"count": 2}
    text, caption, first, second = result.content
    assert (text.type, text.text) == ("text", json.dumps({"count": 2}, indent=2))
    assert (caption.type, caption.text) == ("text", "1. front")
    assert (first.type, first.mime_type) == ("image", "image/jpeg")
    assert base64.b64decode(first.data) == _JPEG
    assert (second.type, second.mime_type) == ("image", "image/png")
    assert base64.b64decode(second.data) == _PNG


async def test_the_structured_part_of_a_tool_result_is_made_json_safe():
    moment = datetime(2026, 6, 11, 9, 30, tzinfo=timezone.utc)
    _image_tool(
        ToolResult(
            structured={"taken_at": moment},
            images=[ToolImage(data=_JPEG, mime_type="image/jpeg")],
        )
    )

    result = await call("image_tool", {})

    assert result.structured_content == {"taken_at": moment.isoformat()}
    assert [content.type for content in result.content] == ["text", "image"]


async def test_an_async_handler_may_return_images():
    @mcp_tool(name="async_image_tool", description="A.", input_schema=NO_ARGUMENTS)
    async def async_image_tool(arguments):
        return ToolResult(
            structured={}, images=(ToolImage(data=_JPEG, mime_type="image/jpeg"),)
        )

    result = await call("async_image_tool", {})

    assert [content.type for content in result.content] == ["text", "image"]


async def test_a_tool_result_whose_structured_part_is_not_a_dict_is_an_error_result():
    _image_tool(ToolResult(structured=[1, 2]))

    result = await call("image_tool", {})

    assert result.is_error is True
    assert _text(result) == "Unexpected return type from tool: list"


@pytest.mark.parametrize("mime_type", ["image/svg+xml", "text/html", "", "IMAGE/JPEG"])
async def test_an_image_of_another_type_is_an_error_result(mime_type):
    _image_tool(
        ToolResult(structured={}, images=(ToolImage(data=_JPEG, mime_type=mime_type),))
    )

    result = await call("image_tool", {})

    assert result.is_error is True
    assert _text(result) == f"Unsupported image type from tool: {mime_type}"
    assert result.structured_content is None


@pytest.mark.parametrize(
    "image",
    [
        ToolImage(data=b"", mime_type="image/jpeg"),
        ToolImage(data="not bytes", mime_type="image/jpeg"),
        ToolImage(data=_JPEG, mime_type=None),
        ToolImage(data=_JPEG, mime_type="image/jpeg", caption=7),
        {"data": _JPEG, "mime_type": "image/jpeg"},
        _JPEG,
    ],
)
async def test_what_is_not_an_image_is_an_error_result(image):
    _image_tool(ToolResult(structured={}, images=(image,)))

    result = await call("image_tool", {})

    assert result.is_error is True
    assert _text(result) == "Invalid image content from tool"


async def test_images_larger_than_the_limit_together_are_an_error_result(monkeypatch):
    from fast_domain.config import config

    monkeypatch.setattr(config.ai, "tool_image_max_bytes", 10)
    six = ToolImage(data=b"123456", mime_type="image/png")
    _image_tool(ToolResult(structured={}, images=(six, six)))

    result = await call("image_tool", {})

    assert result.is_error is True
    assert _text(result) == "Image content too large from tool: 12 bytes (limit 10)"


async def test_images_up_to_the_limit_are_returned(monkeypatch):
    from fast_domain.config import config

    monkeypatch.setattr(config.ai, "tool_image_max_bytes", 12)
    six = ToolImage(data=b"123456", mime_type="image/png")
    _image_tool(ToolResult(structured={}, images=(six, six)))

    result = await call("image_tool", {})

    assert result.is_error is False
    assert [content.type for content in result.content] == ["text", "image", "image"]


def test_the_default_limit_of_images_is_one_mebibyte():
    from fast_domain.ai.config import AiConfig

    assert AiConfig().tool_image_max_bytes == 1024 * 1024
