"""Unit tests for the settings of the default MCP server.

``config.ai.instructions`` is the text the server hands a client about itself,
and ``config.ai.tool_result_text`` chooses how the JSON text of a dict result is
written. Both default to what the server did before they existed.

``config.ai.tool_image_max_bytes`` is checked at startup with them: it must be
an integer.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

# The ai feature requires the optional `ai` extra (mcp). Skip the whole module
# when it is not installed so full-suite collection stays green in a dev
# checkout without the extra.
pytest.importorskip("mcp")

import mcp.types as mcp_types

from fast_domain.ai.api import validate_server_settings
from fast_domain.ai.config import AiConfig, server_settings_problems
from fast_domain.ai.registry import ToolImage, ToolResult, mcp_tool
from fast_domain.ai.server import build_mcp_server
from fast_domain.config import config

pytestmark = pytest.mark.usefixtures("isolated_registry")

_NO_ARGUMENTS = {"type": "object", "properties": {}}


async def _call(name):
    params = mcp_types.CallToolRequestParams(name=name, arguments={})
    entry = build_mcp_server().get_request_handler("tools/call")
    return await entry.handler(None, params)


def test_the_defaults_change_nothing():
    settings = AiConfig()

    assert settings.instructions is None
    assert settings.tool_result_text == "indented"
    assert server_settings_problems(settings) == []


def test_the_server_has_no_instructions_by_default():
    assert build_mcp_server().instructions is None


def test_the_server_carries_the_configured_instructions(monkeypatch):
    monkeypatch.setattr(config.ai, "instructions", "Answer from the tools only. あ")

    assert build_mcp_server().instructions == "Answer from the tools only. あ"


@pytest.mark.parametrize("instructions", ["", "   ", 7, ["text"], b"text"])
def test_instructions_must_be_a_non_empty_string_or_none(instructions):
    problems = server_settings_problems(AiConfig(instructions=instructions))

    assert [problem for problem in problems if problem.startswith("instructions")]


@pytest.mark.parametrize("value", ["", "pretty", "COMPACT", None, 2])
def test_tool_result_text_must_be_a_known_choice(value):
    problems = server_settings_problems(AiConfig(tool_result_text=value))

    assert problems == ["tool_result_text must be one of: indented, compact"]


@pytest.mark.parametrize("value", ["1048576", None, 1.5, True])
def test_tool_image_max_bytes_must_be_an_integer(value):
    problems = server_settings_problems(AiConfig(tool_image_max_bytes=value))

    assert problems == ["tool_image_max_bytes must be an integer"]


@pytest.mark.parametrize("value", [0, -1, 1024, AiConfig().tool_image_max_bytes])
def test_any_integer_is_a_valid_tool_image_max_bytes(value):
    # 0 or less is allowed: no image can be returned then.
    assert server_settings_problems(AiConfig(tool_image_max_bytes=value)) == []


def test_validate_server_settings_rejects_a_non_integer_image_limit():
    cfg = SimpleNamespace(ai=AiConfig(tool_image_max_bytes="1048576"))

    with pytest.raises(RuntimeError) as exc_info:
        validate_server_settings(cfg)

    assert str(exc_info.value).startswith(
        "Invalid config.ai: tool_image_max_bytes must be an integer"
    )


def test_validate_server_settings_raises_listing_every_problem():
    cfg = SimpleNamespace(ai=AiConfig(instructions="", tool_result_text="pretty"))

    with pytest.raises(RuntimeError) as exc_info:
        validate_server_settings(cfg)

    message = str(exc_info.value)
    assert message.startswith("Invalid config.ai: ")
    assert "instructions" in message and "tool_result_text" in message


def test_validate_server_settings_accepts_the_defaults_and_the_choices():
    validate_server_settings(SimpleNamespace(ai=AiConfig()))
    validate_server_settings(
        SimpleNamespace(ai=AiConfig(instructions="Text.", tool_result_text="compact"))
    )


async def test_the_text_of_a_dict_result_is_indented_ascii_by_default():
    @mcp_tool(name="dict_tool", description="Dict.", input_schema=_NO_ARGUMENTS)
    def dict_tool(arguments):
        return {"name": "あ", "items": [1, 2]}

    result = await _call("dict_tool")

    [text] = result.content
    assert text.text == json.dumps({"name": "あ", "items": [1, 2]}, indent=2)
    assert "\\u3042" in text.text


async def test_the_compact_text_has_no_indent_and_keeps_characters(monkeypatch):
    monkeypatch.setattr(config.ai, "tool_result_text", "compact")

    @mcp_tool(name="dict_tool", description="Dict.", input_schema=_NO_ARGUMENTS)
    def dict_tool(arguments):
        return {"name": "あ", "items": [1, 2]}

    result = await _call("dict_tool")

    [text] = result.content
    assert text.text == '{"name":"あ","items":[1,2]}'
    assert json.loads(text.text) == result.structured_content
    assert result.structured_content == {"name": "あ", "items": [1, 2]}
    assert result.is_error is False


async def test_the_compact_text_is_followed_by_the_images_as_before(monkeypatch):
    monkeypatch.setattr(config.ai, "tool_result_text", "compact")

    @mcp_tool(name="image_tool", description="Image.", input_schema=_NO_ARGUMENTS)
    def image_tool(arguments):
        return ToolResult(
            structured={"count": 1},
            images=(ToolImage(data=b"made-up png", mime_type="image/png"),),
        )

    result = await _call("image_tool")

    text, image = result.content
    assert text.text == '{"count":1}'
    assert image.type == "image"


async def test_error_texts_do_not_depend_on_the_choice(monkeypatch):
    monkeypatch.setattr(config.ai, "tool_result_text", "compact")

    @mcp_tool(name="odd_tool", description="Odd.", input_schema=_NO_ARGUMENTS)
    def odd_tool(arguments):
        return [1, 2]

    result = await _call("odd_tool")

    [text] = result.content
    assert result.is_error is True
    assert text.text == "Unexpected return type from tool: list"
