"""Integration tests: the MCP mount serves 2026-07-28 and ``initialize`` clients.

A 2026-07-28 request is one self-contained POST (no ``initialize``, no session):
it carries ``MCP-Protocol-Version`` and ``Mcp-Method`` headers and a ``_meta``
envelope naming the protocol version and the client capabilities. Dual-era
clients such as ChatGPT probe with ``server/discover`` first. The requests here
are built by hand from the wire format, so the tests pin the wire and not the
SDK client. Every request sets ``follow_redirects=False``.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass

import pytest

# The ai feature requires the optional `ai` extra (mcp). Skip the whole module
# when it is not installed so full-suite collection stays green in a dev
# checkout without the extra.
pytest.importorskip("mcp")

from starlette.testclient import TestClient

from fast_domain.ai import registry
from fast_domain.config import config
from fast_domain.testing import create_test_user_with_role
from tests.fixtures.ai_http import build_app

METADATA_URL = "https://api.example.test/.well-known/oauth-protected-resource/mcp"

MODERN_VERSION = "2026-07-28"
LEGACY_VERSION = "2025-06-18"
ACCEPT = "application/json, text/event-stream"

# The 2026-07-28 request envelope (``params._meta``).
_ENVELOPE = {
    "io.modelcontextprotocol/protocolVersion": MODERN_VERSION,
    "io.modelcontextprotocol/clientCapabilities": {},
    "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "1.0"},
}

_ECHO_SCHEMA = {
    "type": "object",
    "properties": {"value": {"type": "integer"}},
    "required": ["value"],
    "additionalProperties": False,
}


def _echo(arguments):
    return {"ok": True, "arguments": arguments}


def _boom(arguments):
    raise RuntimeError("boom")


def _not_a_dict(arguments):
    return [1, 2]


_PNG = b"made-up png bytes"


def _with_image(arguments):
    return registry.ToolResult(
        structured={"count": 1},
        images=(
            registry.ToolImage(data=_PNG, mime_type="image/png", caption="1. front"),
        ),
    )


def _with_a_bad_image(arguments):
    return registry.ToolResult(
        structured={},
        images=(registry.ToolImage(data=_PNG, mime_type="text/html"),),
    )


@pytest.fixture
def tools(isolated_registry):
    for name, schema, handler in (
        ("echo_tool", _ECHO_SCHEMA, _echo),
        ("boom_tool", {"type": "object", "properties": {}}, _boom),
        ("list_tool", {"type": "object", "properties": {}}, _not_a_dict),
        ("image_tool", {"type": "object", "properties": {}}, _with_image),
        ("bad_image_tool", {"type": "object", "properties": {}}, _with_a_bad_image),
    ):
        registry.register_tool(
            registry.ToolDefinition(
                name=name,
                description=f"Test tool {name}.",
                input_schema=schema,
                handler=handler,
            )
        )


@dataclass
class McpSession:
    """A client with a bearer token, posting MCP requests without redirects."""

    client: TestClient
    token: str | None

    def post(self, body, headers=None, path="/mcp", **kwargs):
        request_headers = {"Accept": ACCEPT}
        if self.token is not None:
            request_headers["Authorization"] = f"Bearer {self.token}"
        request_headers.update(headers or {})
        return self.client.post(
            path, json=body, headers=request_headers, follow_redirects=False, **kwargs
        )

    def modern(
        self,
        method,
        params=None,
        *,
        version=MODERN_VERSION,
        path="/mcp",
        extra_headers=None,
        request_id=1,
    ):
        """POST a 2026-07-28 request for ``method`` and return the response."""
        meta = {**_ENVELOPE, "io.modelcontextprotocol/protocolVersion": version}
        body = {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": method,
            "params": {**(params or {}), "_meta": meta},
        }
        headers = {"MCP-Protocol-Version": version, "Mcp-Method": method}
        if method == "tools/call":
            headers["Mcp-Name"] = body["params"]["name"]
        if method == "resources/read":
            headers["Mcp-Name"] = body["params"]["uri"]
        headers.update(extra_headers or {})
        return self.post(body, headers, path=path)

    def legacy(self, method, params=None, *, request_id=1, path="/mcp"):
        """POST an ``initialize``-era request for ``method``."""
        body = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            body["params"] = params
        return self.post(body, {"MCP-Protocol-Version": LEGACY_VERSION}, path=path)


@pytest.fixture(params=["admin", "external"])
def mcp(request, ai_enabled, auth_client_factory, external_auth, idp, tools):
    """A session authorized with a fast-domain admin token or an external token."""
    client = auth_client_factory(build_app())
    with client:
        if request.param == "admin":
            auth = create_test_user_with_role(
                client, email="mcp-modern-admin@example.com", role="admin"
            )
            token = auth["access_token"]
        else:
            token = idp.mint()
        yield McpSession(client, token)


def _call_result(response) -> dict:
    """The parts of a ``tools/call`` result a client sees, on either path."""
    assert response.status_code == 200
    result = response.json()["result"]
    return {
        "content": result["content"],
        "structuredContent": result.get("structuredContent"),
        "isError": result["isError"],
    }


def _call_params(name, arguments):
    params = {"name": name}
    if arguments is not None:
        params["arguments"] = arguments
    return params


# --- 2026-07-28 ----------------------------------------------------------------------


def test_server_discover_is_answered_with_the_modern_version_and_tools(mcp):
    response = mcp.modern("server/discover")

    assert response.status_code == 200
    assert "location" not in response.headers
    assert "mcp-session-id" not in response.headers
    result = response.json()["result"]
    assert MODERN_VERSION in result["supportedVersions"]
    assert "tools" in result["capabilities"]


def test_tools_list_returns_the_registered_tools(mcp):
    response = mcp.modern("tools/list")

    assert response.status_code == 200
    tools = response.json()["result"]["tools"]
    assert [tool["name"] for tool in tools] == [
        definition.name for definition in registry.get_registered_tools()
    ]
    echo = next(tool for tool in tools if tool["name"] == "echo_tool")
    assert echo["description"] == "Test tool echo_tool."
    assert echo["inputSchema"] == _ECHO_SCHEMA
    assert "nextCursor" not in response.json()["result"]


def test_tools_call_returns_the_tool_result(mcp):
    response = mcp.modern("tools/call", _call_params("echo_tool", {"value": 1}))

    expected = {"ok": True, "arguments": {"value": 1}}
    assert _call_result(response) == {
        "content": [{"type": "text", "text": json.dumps(expected, indent=2)}],
        "structuredContent": expected,
        "isError": False,
    }


# Every case answers the same on the 2026-07-28 path and on the ``initialize`` path,
# with the texts the 1.x SDK produced.
_CALL_CASES = [
    pytest.param(
        "echo_tool",
        {"value": 1},
        {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(
                        {"ok": True, "arguments": {"value": 1}}, indent=2
                    ),
                }
            ],
            "structuredContent": {"ok": True, "arguments": {"value": 1}},
            "isError": False,
        },
        id="success",
    ),
    pytest.param(
        "no_such_tool",
        {},
        {
            "content": [{"type": "text", "text": "Unknown tool: no_such_tool"}],
            "structuredContent": None,
            "isError": True,
        },
        id="unknown-tool",
    ),
    pytest.param(
        "echo_tool",
        {"value": "x"},
        {
            "content": [
                {
                    "type": "text",
                    "text": "Input validation error: 'x' is not of type 'integer'",
                }
            ],
            "structuredContent": None,
            "isError": True,
        },
        id="validation-error",
    ),
    pytest.param(
        "echo_tool",
        None,
        {
            "content": [
                {
                    "type": "text",
                    "text": "Input validation error: 'value' is a required property",
                }
            ],
            "structuredContent": None,
            "isError": True,
        },
        id="missing-arguments",
    ),
    pytest.param(
        "boom_tool",
        {},
        {
            "content": [{"type": "text", "text": "boom"}],
            "structuredContent": None,
            "isError": True,
        },
        id="handler-exception",
    ),
    pytest.param(
        "list_tool",
        {},
        {
            "content": [
                {"type": "text", "text": "Unexpected return type from tool: list"}
            ],
            "structuredContent": None,
            "isError": True,
        },
        id="non-dict-result",
    ),
    pytest.param(
        "image_tool",
        {},
        {
            "content": [
                {"type": "text", "text": json.dumps({"count": 1}, indent=2)},
                {"type": "text", "text": "1. front"},
                {
                    "type": "image",
                    "data": base64.b64encode(_PNG).decode("ascii"),
                    "mimeType": "image/png",
                },
            ],
            "structuredContent": {"count": 1},
            "isError": False,
        },
        id="images",
    ),
    pytest.param(
        "bad_image_tool",
        {},
        {
            "content": [
                {
                    "type": "text",
                    "text": "Unsupported image type from tool: text/html",
                }
            ],
            "structuredContent": None,
            "isError": True,
        },
        id="unsupported-image",
    ),
]


@pytest.mark.parametrize(("name", "arguments", "expected"), _CALL_CASES)
def test_tools_call_answers_the_same_on_both_paths(mcp, name, arguments, expected):
    params = _call_params(name, arguments)

    modern = mcp.modern("tools/call", params)
    legacy = mcp.legacy("tools/call", params)

    assert _call_result(modern) == expected
    assert _call_result(legacy) == expected


@pytest.mark.parametrize("path", ["/mcp", "/mcp/"])
def test_both_mount_paths_serve_the_modern_path_without_a_redirect(mcp, path):
    discover = mcp.modern("server/discover", path=path)
    listing = mcp.modern("tools/list", path=path)
    call = mcp.modern(
        "tools/call", _call_params("echo_tool", {"value": 2}), path=path
    )

    for response in (discover, listing, call):
        assert response.status_code == 200
        assert "location" not in response.headers


def test_a_public_host_header_is_not_refused(mcp):
    host = {"Host": "api.example.test"}

    modern = mcp.modern("server/discover", extra_headers=host)
    legacy = mcp.post(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": LEGACY_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1.0"},
            },
        },
        host,
    )

    assert modern.status_code == 200
    assert legacy.status_code == 200


def test_an_unsupported_protocol_version_is_answered_with_the_supported_list(
    mcp, guard_log
):
    response = mcp.modern("tools/list", version="2099-01-01")

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == -32022
    assert error["message"] == "Unsupported protocol version"
    assert error["data"]["requested"] == "2099-01-01"
    assert MODERN_VERSION in error["data"]["supported"]
    [line] = [
        record.getMessage()
        for record in guard_log.records
        if record.getMessage().startswith("MCP transport answered")
    ]
    assert "answered 400 to 'tools/list'" in line
    assert "Unsupported protocol version" in line
    assert "protocol_version='2099-01-01'" in line


def test_an_unsupported_version_header_without_an_envelope_is_an_invalid_request(mcp):
    # The SDK checks the envelope before the version, so a bare header is answered
    # with the missing envelope and not with the supported list.
    response = mcp.post(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        {"MCP-Protocol-Version": "2099-01-01"},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == -32602


def test_a_request_body_over_four_mebibytes_is_refused(mcp):
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "ping",
        "params": {"pad": "x" * (4 << 20)},
    }

    response = mcp.post(body, {"MCP-Protocol-Version": MODERN_VERSION})

    assert response.status_code == 413


def test_the_json_cap_of_create_app_applies_to_the_mount(
    ai_enabled, auth_client_factory, external_auth, idp, tools, monkeypatch
):
    """``build_app()`` has no shared middleware, so this one uses ``create_app()``."""
    from fast_domain import create_app
    from fast_domain.ai.api import ai_lifespan
    from fast_domain.auth.api.routes import create_auth_router

    monkeypatch.setattr(config.auth, "enable", True)
    # Over the default JSON cap and under the limit of the SDK.
    params = {"name": "echo_tool", "arguments": {"value": 1}, "pad": "x" * (3 << 20)}

    def call(token):
        app = create_app(routers=[create_auth_router()], lifespan=ai_lifespan)
        with auth_client_factory(app) as client:
            return McpSession(client, token).modern("tools/call", params)

    assert call(None).status_code == 401
    assert call(idp.mint()).status_code == 413

    monkeypatch.setattr(config.files, "max_json_body_bytes", 0)
    assert call(idp.mint()).status_code == 200


# --- initialize ----------------------------------------------------------------------


def test_the_initialize_path_still_works(mcp):
    initialize = mcp.post(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": LEGACY_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "1.0"},
            },
        }
    )
    initialized = mcp.post(
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"MCP-Protocol-Version": LEGACY_VERSION},
    )
    listing = mcp.legacy("tools/list", request_id=2)
    call = mcp.legacy("tools/call", _call_params("echo_tool", {"value": 3}), request_id=3)

    assert initialize.status_code == 200
    result = initialize.json()["result"]
    assert result["protocolVersion"] == LEGACY_VERSION
    assert result["serverInfo"]["name"] == "fast-domain-ai"
    assert initialized.status_code == 202
    assert listing.status_code == 200
    assert {tool["name"] for tool in listing.json()["result"]["tools"]} == {
        "echo_tool",
        "boom_tool",
        "list_tool",
        "image_tool",
        "bad_image_tool",
    }
    assert call.status_code == 200
    assert call.json()["result"]["structuredContent"] == {
        "ok": True,
        "arguments": {"value": 3},
    }


# --- the guard -----------------------------------------------------------------------


def test_an_anonymous_server_discover_is_answered_by_the_guard(
    ai_enabled, auth_client_factory, external_auth, tools
):
    client = auth_client_factory(build_app())
    with client:
        response = McpSession(client, None).modern("server/discover")

    assert response.status_code == 401
    assert "location" not in response.headers
    assert response.headers["www-authenticate"] == (
        f'Bearer resource_metadata="{METADATA_URL}"'
    )


# --- the settings of the default server ------------------------------------------------

_INSTRUCTIONS = "Answer from the tools only. \u3042"

_INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": LEGACY_VERSION,
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "1.0"},
    },
}


@pytest.fixture
def instructions(monkeypatch):
    """Set before the app starts: the server is built with them."""
    monkeypatch.setattr(config.ai, "instructions", _INSTRUCTIONS)
    return _INSTRUCTIONS


def test_no_instructions_are_sent_by_default(mcp):
    discover = mcp.modern("server/discover")
    initialize = mcp.post(_INITIALIZE)

    assert discover.json()["result"].get("instructions") is None
    assert initialize.json()["result"].get("instructions") is None


def test_the_configured_instructions_reach_a_client_on_both_paths(instructions, mcp):
    discover = mcp.modern("server/discover")
    initialize = mcp.post(_INITIALIZE)

    assert discover.status_code == 200
    assert discover.json()["result"]["instructions"] == instructions
    assert initialize.status_code == 200
    assert initialize.json()["result"]["instructions"] == instructions


def test_the_compact_text_is_the_same_on_both_paths(mcp, monkeypatch):
    monkeypatch.setattr(config.ai, "tool_result_text", "compact")
    params = _call_params("echo_tool", {"value": 1})

    modern = mcp.modern("tools/call", params)
    legacy = mcp.legacy("tools/call", params)

    expected = {
        "content": [{"type": "text", "text": '{"ok":true,"arguments":{"value":1}}'}],
        "structuredContent": {"ok": True, "arguments": {"value": 1}},
        "isError": False,
    }
    assert _call_result(modern) == expected
    assert _call_result(legacy) == expected


# --- views (MCP Apps) --------------------------------------------------------------

_VIEW = "ui://example/photo-1.html"
_VIEW_META = {"ui": {"prefersBorder": False, "csp": {"connectDomains": []}}}


def _photo(arguments):
    return registry.ToolResult(
        structured={"found": True},
        meta={"image": {"data": "bWFkZS11cA==", "mimeType": "image/jpeg"}},
    )


@pytest.fixture
def view(tools):
    """A view and the tool that names it, registered before the app starts."""
    registry.register_resource(
        registry.ResourceDefinition(
            uri=_VIEW,
            name="photo_view",
            mime_type=registry.MCP_APP_MIME_TYPE,
            read=lambda: "<p>photo</p>",
            meta=_VIEW_META,
        )
    )
    registry.register_tool(
        registry.ToolDefinition(
            name="photo_tool",
            description="Photo.",
            input_schema={"type": "object", "properties": {}},
            handler=_photo,
            meta={"ui": {"resourceUri": _VIEW}},
        )
    )


def test_without_resources_no_resources_are_offered_and_no_tool_has_meta(mcp):
    discover = mcp.modern("server/discover")
    listing = mcp.modern("tools/list")

    assert "resources" not in discover.json()["result"]["capabilities"]
    assert all("_meta" not in tool for tool in listing.json()["result"]["tools"])


def test_a_tool_that_names_a_view_is_listed_with_its_meta(view, mcp):
    listing = mcp.modern("tools/list")

    tools = {tool["name"]: tool for tool in listing.json()["result"]["tools"]}
    assert tools["photo_tool"]["_meta"] == {"ui": {"resourceUri": _VIEW}}
    assert "_meta" not in tools["echo_tool"]


def test_a_view_is_listed_and_read_the_same_on_both_paths(view, mcp):
    for listing in (mcp.modern("resources/list"), mcp.legacy("resources/list")):
        assert listing.status_code == 200
        assert listing.json()["result"]["resources"] == [
            {
                "uri": _VIEW,
                "name": "photo_view",
                "mimeType": "text/html;profile=mcp-app",
                "_meta": _VIEW_META,
            }
        ]
    for read in (
        mcp.modern("resources/read", {"uri": _VIEW}),
        mcp.legacy("resources/read", {"uri": _VIEW}),
    ):
        assert read.status_code == 200
        assert read.json()["result"]["contents"] == [
            {
                "uri": _VIEW,
                "mimeType": "text/html;profile=mcp-app",
                "_meta": _VIEW_META,
                "text": "<p>photo</p>",
            }
        ]


def test_an_unknown_view_is_an_error_on_both_paths(view, mcp):
    for read in (
        mcp.modern("resources/read", {"uri": "ui://example/missing.html"}),
        mcp.legacy("resources/read", {"uri": "ui://example/missing.html"}),
    ):
        error = read.json()["error"]
        assert error["code"] == -32602
        assert error["message"] == "Unknown resource: ui://example/missing.html"


def test_the_meta_of_a_result_reaches_the_client_on_both_paths(view, mcp):
    params = _call_params("photo_tool", {})

    for call in (mcp.modern("tools/call", params), mcp.legacy("tools/call", params)):
        result = call.json()["result"]
        # The 2026-07-28 path adds the SDK's own serverInfo next to the tool's keys.
        assert result["_meta"]["image"] == {
            "data": "bWFkZS11cA==",
            "mimeType": "image/jpeg",
        }
        assert result["structuredContent"] == {"found": True}


# --- titles and annotations --------------------------------------------------------


@pytest.fixture
def annotated_tool(tools):
    """A tool with a title and annotations, registered before the app starts."""
    registry.register_tool(
        registry.ToolDefinition(
            name="annotated_tool",
            description="Annotated.",
            input_schema={"type": "object", "properties": {}},
            handler=_echo,
            title="An annotated tool",
            annotations=registry.ToolAnnotations(
                read_only_hint=True, destructive_hint=False, open_world_hint=False
            ),
        )
    )


def test_the_title_and_the_annotations_are_listed_on_both_paths(annotated_tool, mcp):
    for listing in (mcp.modern("tools/list"), mcp.legacy("tools/list")):
        assert listing.status_code == 200
        tools = {tool["name"]: tool for tool in listing.json()["result"]["tools"]}
        assert tools["annotated_tool"] == {
            "name": "annotated_tool",
            "title": "An annotated tool",
            "description": "Annotated.",
            "inputSchema": {"type": "object", "properties": {}},
            "annotations": {
                "readOnlyHint": True,
                "destructiveHint": False,
                "openWorldHint": False,
            },
        }
        assert tools["echo_tool"] == {
            "name": "echo_tool",
            "description": "Test tool echo_tool.",
            "inputSchema": _ECHO_SCHEMA,
        }
