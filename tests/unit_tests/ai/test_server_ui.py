"""Unit tests for views on the default MCP server (MCP Apps).

A tool may name a view in its metadata (``@mcp_tool(meta=...)``), the view is
a registered resource (``@mcp_resource``) served by ``resources/list`` and
``resources/read``, and a tool result may carry data for the view only
(``ToolResult.meta``). A server without registered resources answers as before.
"""

from __future__ import annotations

import base64
import json
from datetime import datetime, timezone

import pytest

# The ai feature requires the optional `ai` extra (mcp). Skip the whole module
# when it is not installed so full-suite collection stays green in a dev
# checkout without the extra.
pytest.importorskip("mcp")

import mcp.types as mcp_types
from mcp.shared.exceptions import MCPError

from fast_domain.ai.registry import (
    MCP_APP_MIME_TYPE,
    ResourceDefinition,
    ToolImage,
    ToolResult,
    get_registered_resources,
    get_resource,
    mcp_resource,
    mcp_tool,
)
from fast_domain.ai.server import build_mcp_server

pytestmark = pytest.mark.usefixtures("isolated_registry")

_NO_ARGUMENTS = {"type": "object", "properties": {}}
_VIEW = "ui://example/photo-1.html"
_VIEW_META = {"ui": {"prefersBorder": False, "csp": {"connectDomains": []}}}


async def _request(method, params=None):
    entry = build_mcp_server().get_request_handler(method)
    return await entry.handler(None, params)


def _register_view(html="<p>photo</p>", meta=_VIEW_META):
    @mcp_resource(_VIEW, name="photo_view", mime_type=MCP_APP_MIME_TYPE, meta=meta)
    def photo_view():
        return html

    return photo_view


# --- registry ----------------------------------------------------------------------


def test_a_resource_is_registered_by_its_uri_and_stays_callable():
    view = _register_view()

    definition = get_resource(_VIEW)
    assert isinstance(definition, ResourceDefinition)
    assert (definition.name, definition.mime_type, definition.meta) == (
        "photo_view",
        "text/html;profile=mcp-app",
        _VIEW_META,
    )
    assert definition.read is view
    assert view() == "<p>photo</p>"


def test_registering_a_resource_again_replaces_it():
    _register_view("<p>first</p>")
    _register_view("<p>second</p>")

    assert [d.uri for d in get_registered_resources()] == [_VIEW]
    assert get_resource(_VIEW).read() == "<p>second</p>"


def test_a_tool_keeps_its_meta():
    @mcp_tool(
        name="photo_tool",
        description="Photo.",
        input_schema=_NO_ARGUMENTS,
        meta={"ui": {"resourceUri": _VIEW}},
    )
    def photo_tool(arguments):
        return {}

    from fast_domain.ai.registry import get_tool

    assert get_tool("photo_tool").meta == {"ui": {"resourceUri": _VIEW}}


# --- a server without resources answers as before -------------------------------


def test_a_server_without_resources_does_not_offer_them():
    server = build_mcp_server()

    assert server.get_request_handler("resources/list") is None
    assert server.get_request_handler("resources/read") is None
    assert server.create_initialization_options().capabilities.resources is None


async def test_a_tool_without_meta_is_listed_without_meta():
    @mcp_tool(name="plain_tool", description="Plain.", input_schema=_NO_ARGUMENTS)
    def plain_tool(arguments):
        return {}

    listed = await _request("tools/list")

    [tool] = listed.tools
    assert tool.meta is None
    assert "_meta" not in tool.model_dump(by_alias=True, exclude_none=True)


# --- resources --------------------------------------------------------------------


async def test_registered_resources_are_listed_with_their_meta():
    _register_view()

    listed = await _request("resources/list")

    [resource] = listed.resources
    assert str(resource.uri) == _VIEW
    assert (resource.name, resource.mime_type, resource.meta) == (
        "photo_view",
        MCP_APP_MIME_TYPE,
        _VIEW_META,
    )
    capabilities = build_mcp_server().create_initialization_options().capabilities
    assert capabilities.resources is not None


async def test_a_resource_is_read_as_text_with_its_type_and_meta():
    _register_view("<p>あ</p>")

    read = await _request(
        "resources/read", mcp_types.ReadResourceRequestParams(uri=_VIEW)
    )

    [content] = read.contents
    assert isinstance(content, mcp_types.TextResourceContents)
    assert (str(content.uri), content.text, content.mime_type, content.meta) == (
        _VIEW,
        "<p>あ</p>",
        MCP_APP_MIME_TYPE,
        _VIEW_META,
    )


async def test_a_resource_of_bytes_is_read_as_a_blob():
    @mcp_resource("ui://example/icon.png", name="icon", mime_type="image/png")
    def icon():
        return b"made-up png"

    read = await _request(
        "resources/read",
        mcp_types.ReadResourceRequestParams(uri="ui://example/icon.png"),
    )

    [content] = read.contents
    assert isinstance(content, mcp_types.BlobResourceContents)
    assert base64.b64decode(content.blob) == b"made-up png"
    assert content.mime_type == "image/png"


async def test_an_async_resource_is_awaited():
    @mcp_resource("ui://example/late.html", name="late", mime_type=MCP_APP_MIME_TYPE)
    async def late():
        return "<p>late</p>"

    read = await _request(
        "resources/read",
        mcp_types.ReadResourceRequestParams(uri="ui://example/late.html"),
    )

    assert read.contents[0].text == "<p>late</p>"


async def test_an_unknown_resource_is_an_invalid_params_error():
    _register_view()

    with pytest.raises(MCPError) as caught:
        await _request(
            "resources/read",
            mcp_types.ReadResourceRequestParams(uri="ui://example/missing.html"),
        )

    assert caught.value.error.code == mcp_types.INVALID_PARAMS
    assert caught.value.error.message == "Unknown resource: ui://example/missing.html"


async def test_a_resource_that_fails_is_an_internal_error_without_its_text():
    @mcp_resource("ui://example/broken.html", name="broken", mime_type=MCP_APP_MIME_TYPE)
    def broken():
        raise RuntimeError("secret value 12345")

    with pytest.raises(MCPError) as caught:
        await _request(
            "resources/read",
            mcp_types.ReadResourceRequestParams(uri="ui://example/broken.html"),
        )

    assert caught.value.error.code == mcp_types.INTERNAL_ERROR
    assert caught.value.error.message == "Failed to read resource: ui://example/broken.html"
    assert "12345" not in json.dumps(caught.value.error.model_dump(mode="json"))


@pytest.mark.parametrize("content", [None, 7, ["<p>"]])
async def test_a_resource_that_is_not_text_or_bytes_is_an_internal_error(content):
    @mcp_resource("ui://example/odd.html", name="odd", mime_type=MCP_APP_MIME_TYPE)
    def odd():
        return content

    with pytest.raises(MCPError) as caught:
        await _request(
            "resources/read",
            mcp_types.ReadResourceRequestParams(uri="ui://example/odd.html"),
        )

    assert caught.value.error.code == mcp_types.INTERNAL_ERROR


# --- tools that name a view, and data for the view --------------------------------


async def test_a_tool_is_listed_with_its_meta():
    @mcp_tool(
        name="photo_tool",
        description="Photo.",
        input_schema=_NO_ARGUMENTS,
        meta={"ui": {"resourceUri": _VIEW}},
    )
    def photo_tool(arguments):
        return {}

    listed = await _request("tools/list")

    [tool] = listed.tools
    assert tool.meta == {"ui": {"resourceUri": _VIEW}}
    assert tool.model_dump(by_alias=True, exclude_none=True)["_meta"] == {
        "ui": {"resourceUri": _VIEW}
    }


async def test_the_meta_of_a_tool_result_reaches_the_result_made_json_safe():
    moment = datetime(2026, 6, 11, 9, 30, tzinfo=timezone.utc)

    @mcp_tool(name="photo_tool", description="Photo.", input_schema=_NO_ARGUMENTS)
    def photo_tool(arguments):
        return ToolResult(
            structured={"found": True},
            images=(ToolImage(data=b"made-up jpeg", mime_type="image/jpeg"),),
            meta={"image": {"data": "bWFkZS11cA==", "taken_at": moment}},
        )

    result = await _request(
        "tools/call", mcp_types.CallToolRequestParams(name="photo_tool", arguments={})
    )

    assert result.is_error is False
    assert result.meta == {
        "image": {"data": "bWFkZS11cA==", "taken_at": moment.isoformat()}
    }
    assert result.structured_content == {"found": True}
    # The meta is for the client, not in the text the model reads.
    assert "bWFkZS11cA==" not in result.content[0].text
    assert [content.type for content in result.content] == ["text", "image"]


async def test_a_dict_result_and_a_tool_result_without_meta_carry_no_meta():
    @mcp_tool(name="plain_tool", description="Plain.", input_schema=_NO_ARGUMENTS)
    def plain_tool(arguments):
        return ToolResult(structured={"ok": True})

    result = await _request(
        "tools/call", mcp_types.CallToolRequestParams(name="plain_tool", arguments={})
    )

    assert result.meta is None


@pytest.mark.parametrize("meta", [[1, 2], "text", 7])
async def test_meta_that_is_not_a_dict_is_an_error_result(meta):
    @mcp_tool(name="odd_tool", description="Odd.", input_schema=_NO_ARGUMENTS)
    def odd_tool(arguments):
        return ToolResult(structured={}, meta=meta)

    result = await _request(
        "tools/call", mcp_types.CallToolRequestParams(name="odd_tool", arguments={})
    )

    assert result.is_error is True
    assert result.content[0].text == (
        f"Unexpected meta from tool: {type(meta).__name__}"
    )
    assert result.meta is None
