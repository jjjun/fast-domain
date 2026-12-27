"""Unit tests for the servers that ``fast_domain.ai.entry`` builds from toolsets."""

from __future__ import annotations

import asyncio
import gc
import json
import logging
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

import pytest

# The ai feature requires the optional `ai` extra (mcp).
pytest.importorskip("mcp")

import mcp.types as mcp_types
from mcp.server.lowlevel import Server
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import (
    ResourceError,
    ResourceNotFoundError,
    ToolError,
)
from mcp.shared.exceptions import MCPError

from fast_domain.ai.entry import Part, build_entry, build_server
from fast_domain.ai.registry import (
    MCP_APP_MIME_TYPE,
    ToolAnnotations,
    ToolImage,
    ToolResult,
    mcp_resource,
    mcp_tool,
)
from fast_domain.ai.server import build_mcp_server
from fast_domain.ai.toolset import Toolset
from fast_domain.config import config
from tests.fixtures.ai_server import NO_ARGUMENTS, connected_session
from tests.fixtures.ai_wire import PROTOCOLS, wire

ENTRY_LOGGER = "fast_domain.ai.entry"
SECRET = "login failed for host 10.0.0.9"


@dataclass
class Client:
    """The connection of the toolsets below."""

    label: str


class Refused(Exception):
    """An error whose text a caller may see."""


class ConnectionLog:
    """Makes ``connect`` functions, and records what was opened and closed."""

    def __init__(self) -> None:
        self.events: list[str] = []

    def to(self, label: str, value=None):
        @asynccontextmanager
        async def connect():
            self.events.append(f"open {label}")
            try:
                yield Client(label) if value is None else value
            finally:
                self.events.append(f"close {label}")

        return connect


@pytest.fixture
def connections():
    return ConnectionLog()


def connect_to(label):
    return ConnectionLog().to(label)


def typed_toolset(name="shop", *tools, **rules):
    """A toolset with a typed tool per name; each returns its connection."""
    toolset = Toolset(name, connection=Client, **rules)
    for tool in tools or ("whose",):

        async def whose(ctx: Context, n: int = 0) -> dict:
            before = ctx.request_context.lifespan_context.label
            await asyncio.sleep(0)
            after = ctx.request_context.lifespan_context.label
            return {"before": before, "after": after, "n": n}

        toolset.tool(tool)(whose)
    return toolset


def handwritten_toolset(name="ct", *tools, **rules):
    toolset = Toolset(name, **rules)
    for tool in tools or ("echo",):
        toolset.tool(tool, description="Echo.", input_schema=NO_ARGUMENTS)(
            lambda arguments, tool=tool: {"tool": tool, "arguments": arguments}
        )
    return toolset


def dump(model):
    return model.model_dump(mode="json", by_alias=True, exclude_none=True)


async def shown(server):
    """What a client sees of ``server``, without calling a tool."""
    async with connected_session(server) as (session, initialized):
        return {
            "initialize": dump(initialized),
            "tools": dump(await session.list_tools()),
            "resources": dump(await session.list_resources()),
        }


async def call(server, name, arguments=None):
    async with connected_session(server) as (session, _):
        return await session.call_tool(name, arguments or {})


async def error_text(server, name, arguments=None):
    result = await call(server, name, arguments)
    assert result.is_error is True
    [content] = result.content
    return content.text


async def start(server):
    async with server.lifespan(server):
        pass


def entry_log(caplog):
    """The lines that the entries logged."""
    return [r.getMessage() for r in caplog.records if r.name == ENTRY_LOGGER]


@contextmanager
def marked():
    """A plain context manager, as ``around`` makes them."""
    yield


# --- both ways to write a tool ---------------------------------------------------


async def test_an_entry_shows_what_the_default_mount_shows(isolated_registry):
    marks = {
        "title": "Find",
        "annotations": ToolAnnotations(read_only_hint=True, open_world_hint=False),
        "meta": {"ui": {"resourceUri": "ui://app/view.html"}},
    }
    schema = {
        "type": "object",
        "properties": {"n": {"type": "integer", "maximum": 3}},
        "additionalProperties": False,
    }
    view = {
        "name": "view",
        "title": "View",
        "mime_type": MCP_APP_MIME_TYPE,
        "meta": {"ui": {"prefersBorder": False}},
    }

    def find(arguments):
        return ToolResult(
            structured={"名前": arguments},
            images=(ToolImage(data=b"png", mime_type="image/png", caption="1."),),
            meta={"k": 1},
        )

    def render():
        return "<p>view</p>"

    toolset = Toolset("app")
    toolset.tool("find", description="Find.", input_schema=schema, **marks)(find)
    toolset.resource("ui://app/view.html", **view)(render)
    mcp_tool("find", "Find.", schema, **marks)(find)
    mcp_resource("ui://app/view.html", **view)(render)
    entry, default = build_server("fast-domain-ai", [Part(toolset)]), build_mcp_server()

    assert await shown(entry) == await shown(default)
    for arguments in ({"n": 1}, {"n": 9}, {"other": 1}):
        assert await call(entry, "find", arguments) == await call(
            default, "find", arguments
        )
    async with connected_session(entry) as (session, _):
        read = await session.read_resource("ui://app/view.html")
    async with connected_session(default) as (session, _):
        assert dump(read) == dump(await session.read_resource("ui://app/view.html"))


async def test_a_typed_tool_is_listed_and_answered_as_the_sdk_does():
    async def add(ctx: Context, a: int, b: int = 2) -> dict[str, int]:
        """Add two numbers."""
        return {"sum": a + b}

    sdk_annotations = mcp_types.ToolAnnotations(read_only_hint=True)
    sdk = MCPServer("shop")
    sdk.tool(title="Add", annotations=sdk_annotations, meta={"k": 1})(add)
    toolset = Toolset("shop")
    toolset.tool(title="Add", annotations=sdk_annotations, meta={"k": 1})(add)
    ours = Toolset("shop")
    marks = ToolAnnotations(read_only_hint=True)
    ours.tool(title="Add", annotations=marks, meta={"k": 1})(add)
    expected = [dump(tool) for tool in await sdk.list_tools()]

    for chosen in (toolset, ours):
        server = build_server("shop", [Part(chosen)])
        async with connected_session(server) as (session, _):
            listed = await session.list_tools()
            result = await session.call_tool("add", {"a": 1})

        assert [dump(tool) for tool in listed.tools] == expected
        assert dump(result) == dump(await sdk.call_tool("add", {"a": 1}))


async def test_the_result_settings_apply_to_a_handwritten_schema(monkeypatch):
    toolset = Toolset("app")

    @toolset.tool("photo", description="Photo.", input_schema=NO_ARGUMENTS)
    def photo(arguments):
        return ToolResult(
            structured={"名前": 1}, images=(ToolImage(b"1234", "image/png"),)
        )

    server = build_server("app", [Part(toolset)])
    monkeypatch.setattr(config.ai, "tool_result_text", "compact")
    assert (await call(server, "photo")).content[0].text == '{"名前":1}'

    monkeypatch.setattr(config.ai, "tool_image_max_bytes", 3)
    assert (await call(server, "photo")).is_error is True


async def test_an_async_handler_with_a_handwritten_schema_is_awaited():
    toolset = Toolset("app")

    @toolset.tool("slow", description="Slow.", input_schema=NO_ARGUMENTS)
    async def slow(arguments):
        await asyncio.sleep(0)
        return {"ok": True}

    result = await call(build_server("app", [Part(toolset)]), "slow")

    assert result.structured_content == {"ok": True}


async def test_the_server_tells_a_client_about_itself():
    icon = mcp_types.Icon(src="data:image/png;base64,AA==", mime_type="image/png")
    server = build_server(
        "shop",
        [Part(handwritten_toolset())],
        title="The shop",
        icons=(icon,),
        instructions="Only read.",
    )

    async with connected_session(server) as (_, initialized):
        pass

    info = initialized.server_info
    assert (info.name, info.title, info.icons) == ("shop", "The shop", [icon])
    assert initialized.instructions == "Only read."
    assert isinstance(server, Server)


async def test_a_mount_tells_a_client_the_same_about_itself():
    icon = mcp_types.Icon(src="https://shop.example.test/icon.png")
    pair = build_entry(
        "shop",
        [Part(handwritten_toolset())],
        title="The shop",
        icons=[icon],
        instructions="Ask about the shop.",
    )

    async with wire(*pair) as client:
        params = {
            "protocolVersion": PROTOCOLS[0],
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "1.0"},
        }
        _, body = await client.post(PROTOCOLS[0], "initialize", params)

    result = body["result"]
    assert result["serverInfo"]["name"] == "shop"
    assert result["serverInfo"]["title"] == "The shop"
    assert result["serverInfo"]["icons"] == [{"src": icon.src}]
    assert result["instructions"] == "Ask about the shop."


async def test_an_unknown_tool_is_answered_as_at_the_default_mount():
    server = build_server("app", [Part(handwritten_toolset())])

    assert await error_text(server, "nowhere") == "Unknown tool: nowhere"


# --- parts and their connections -------------------------------------------------


async def test_two_entries_of_one_toolset_keep_their_connections_apart(connections):
    toolset = typed_toolset()
    servers = {
        label: build_server(label, [Part(toolset, connect=connections.to(label))])
        for label in ("a", "b")
    }

    async with (
        connected_session(servers["a"]) as (a, _),
        connected_session(servers["b"]) as (b, _),
    ):
        calls = [
            (label, n, session.call_tool("whose", {"n": n}))
            for n in range(25)
            for label, session in (("a", a), ("b", b))
        ]
        results = await asyncio.gather(*(call for *_, call in calls))

    for (label, n, _), result in zip(calls, results, strict=True):
        answer = json.loads(result.content[0].text)
        assert answer == {"before": label, "after": label, "n": n}
    # One connection per entry, however many calls.
    assert sorted(connections.events) == ["close a", "close b", "open a", "open b"]


async def test_each_part_sees_only_its_own_connection(connections):
    seen = {}
    ct = handwritten_toolset("ct", "echo")

    @ct.tool()
    async def connectionless(ctx: Context) -> str:
        seen["ct"] = ctx.request_context.lifespan_context
        return ""

    @ct.resource("app://ct")
    async def ct_resource() -> str:
        return "ct"

    server = build_server(
        "dev",
        [
            Part(ct),
            Part(typed_toolset("one", "one"), connect=connections.to("1")),
            Part(typed_toolset("two", "two"), connect=connections.to("2")),
        ],
    )

    async with connected_session(server) as (session, _):
        names = [tool.name for tool in (await session.list_tools()).tools]
        one, two = await asyncio.gather(
            session.call_tool("one", {}), session.call_tool("two", {})
        )
        await session.call_tool("connectionless", {})

    assert names == ["echo", "connectionless", "one", "two"]
    assert json.loads(one.content[0].text)["before"] == "1"
    assert json.loads(two.content[0].text)["before"] == "2"
    assert seen == {"ct": None}
    # Opened in the order of the parts and closed in reverse.
    assert connections.events == ["open 1", "open 2", "close 2", "close 1"]


async def test_a_server_can_be_started_again(connections):
    server = build_server("a", [Part(typed_toolset(), connect=connections.to("a"))])

    await start(server)
    await start(server)

    assert connections.events == ["open a", "close a"] * 2


# --- what stops the startup ------------------------------------------------------


def _with_connect(toolset, **options):
    return Part(toolset, connect=connect_to("a"), **options)


@pytest.mark.parametrize(
    ("parts", "expected"),
    [
        (lambda: [], "MCP entry 'dev' has no part"),
        (
            lambda: [Part(typed_toolset())],
            "MCP entry 'dev': toolset 'shop' needs a connection (Client)",
        ),
        (
            lambda: [_with_connect(handwritten_toolset())],
            "MCP entry 'dev': toolset 'ct' has no connection, but",
        ),
        (
            lambda: [_with_connect(typed_toolset(), only=("whose", "whos"))],
            "MCP entry 'dev': toolset 'shop' has no tool named 'whos'",
        ),
        (
            lambda: [_with_connect(typed_toolset(), only="whose")],
            "MCP entry 'dev': toolset 'shop': only must be a list of tool names",
        ),
        (
            lambda: [Part(Toolset("empty"))],
            "MCP entry 'dev': toolset 'empty' serves no tool and no resource",
        ),
        (
            lambda: [_with_connect(typed_toolset(), only=())],
            "MCP entry 'dev': toolset 'shop' serves no tool and no resource",
        ),
        (
            lambda: [
                Part(handwritten_toolset("ct", "whose")),
                _with_connect(typed_toolset()),
            ],
            "MCP entry 'dev': two tools are named 'whose' (toolsets 'ct' and 'shop')",
        ),
        (
            lambda: [Part(handwritten_toolset(), around=marked())],
            "MCP entry 'dev': toolset 'ct': around must be the function that makes the "
            "context manager, not a context manager",
        ),
        (
            lambda: [Part(handwritten_toolset(), around="marked")],
            "MCP entry 'dev': toolset 'ct': around must be a function that makes a "
            "context manager, got str",
        ),
        (
            lambda: [Part(typed_toolset(), connect=connect_to("a")())],
            "MCP entry 'dev': toolset 'shop': connect must be the function that makes "
            "the context manager, not a context manager",
        ),
        (
            lambda: [Part(typed_toolset(), connect=Client("a"))],
            "MCP entry 'dev': toolset 'shop': connect must be a function that makes a "
            "context manager, got Client",
        ),
    ],
)
def test_a_wrong_entry_is_refused_when_it_is_built(parts, expected):
    with pytest.raises(RuntimeError) as exc_info:
        build_server("dev", parts())

    assert expected in str(exc_info.value)


@pytest.mark.parametrize(
    "schema",
    [
        # Refused by the older generation of the protocol only.
        {"type": "object", "properties": []},
        {"type": "object", "required": "n"},
        # Not JSON. The id is written out because str() of the schema holds the
        # memory address of the object.
        pytest.param(
            {"type": "object", "default": object()},
            id="{'type': 'object', 'default': object()}",
        ),
    ],
    ids=str,
)
def test_a_tool_that_would_break_the_listing_is_refused(schema):
    toolset = handwritten_toolset("ct", "good")
    toolset.tool("bad", description="Text.", input_schema=schema)(lambda arguments: {})

    with pytest.raises(RuntimeError) as exc_info:
        build_server("dev", [Part(toolset)])

    assert str(exc_info.value).startswith(
        "MCP entry 'dev': toolset 'ct': tool 'bad' cannot be listed: "
    )
    # A tool that is not served does no harm.
    build_server("dev", [Part(toolset, only=["good"])])


async def test_errors_and_log_lines_tell_entries_of_one_name_apart(caplog):
    with pytest.raises(RuntimeError) as exc_info:
        build_server("shop", [Part(Toolset("empty"))], title="Shop A")
    assert str(exc_info.value).startswith(
        "MCP entry 'shop' ('Shop A'): toolset 'empty' serves no tool"
    )

    toolset = Toolset("shop")

    @toolset.tool()
    def crashes() -> str:
        raise RuntimeError("boom")

    with caplog.at_level(logging.INFO, logger=ENTRY_LOGGER):
        for title in ("Shop A", "Shop B"):
            server = build_server("shop", [Part(toolset)], title=title)
            await call(server, "crashes")

    assert entry_log(caplog) == [
        f"MCP entry 'shop' ({title!r}): tool 'crashes' raised an unexpected exception"
        for title in ("Shop A", "Shop B")
    ]


async def test_a_connect_that_returns_no_context_manager_stops_the_startup(recwarn):
    async def coroutine():
        raise AssertionError("must not run")

    async def generator():
        yield Client("a")

    for connect, given in (
        (coroutine, "coroutine"),
        (generator, "async_generator"),
        (lambda: None, "NoneType"),
        (marked, "_GeneratorContextManager"),
    ):
        server = build_server("dev", [Part(typed_toolset(), connect=connect)])
        with pytest.raises(RuntimeError) as exc_info:
            await start(server)
        assert str(exc_info.value) == (
            "MCP entry 'dev': toolset 'shop': connect must return an async context "
            f"manager, got {given} (is @asynccontextmanager missing?)"
        )
        del exc_info
        gc.collect()
    assert not [w for w in recwarn if "never awaited" in str(w.message)]


async def test_a_connection_of_another_type_stops_the_startup(connections):
    connect = connections.to("a", value="not a client")
    server = build_server("dev", [Part(typed_toolset(), connect=connect)])

    with pytest.raises(RuntimeError) as exc_info:
        await start(server)

    assert str(exc_info.value) == (
        "MCP entry 'dev': toolset 'shop' needs a connection of type Client, but "
        "connect provided str"
    )
    assert connections.events == ["open a", "close a"]


async def test_a_wrong_connection_is_a_plain_error_at_the_start_of_the_mount():
    connect = ConnectionLog().to("a", value="not a client")
    _, lifespan = build_entry("dev", [Part(typed_toolset(), connect=connect)])

    with pytest.raises(RuntimeError, match="needs a connection of type Client"):
        async with lifespan:
            pass


@pytest.mark.parametrize("uri", ["ui://app/view.html", "ui://app/view-{version}.html"])
def test_two_parts_with_one_resource_uri_are_refused(uri):
    one, two = Toolset("one"), Toolset("two")
    for toolset in (one, two):
        toolset.resource(uri, name="view")(
            (lambda version: "") if "{" in uri else (lambda: "")
        )

    with pytest.raises(RuntimeError) as exc_info:
        build_server("dev", [Part(one), Part(two)])

    assert str(exc_info.value) == (
        f"MCP entry 'dev': two resources have the URI {uri!r} "
        "(toolsets 'one' and 'two')"
    )


def test_what_the_sdk_refuses_names_the_entry_and_the_toolset():
    tools = Toolset("shop")

    @tools.tool()
    def unusable(value: ConnectionLog) -> str:
        return ""

    with pytest.raises(RuntimeError) as exc_info:
        build_server("dev", [Part(tools)])
    assert str(exc_info.value).startswith(
        "MCP entry 'dev': toolset 'shop': tool 'unusable' cannot be served: "
    )
    tools.tool("usable")(lambda: "")
    build_server("dev", [Part(tools, only=["usable"])])

    screens = Toolset("shop")
    screens.resource("ui://app/view-{version}.html")(lambda other: "")
    with pytest.raises(RuntimeError) as exc_info:
        build_server("dev", [Part(screens)])
    assert str(exc_info.value).startswith(
        "MCP entry 'dev': toolset 'shop': resource 'ui://app/view-{version}.html' "
        "cannot be served: "
    )

    unreadable = Toolset("shop")
    unreadable.resource("ui://app/{version.html", name="view")(lambda version: "")
    with pytest.raises(RuntimeError) as exc_info:
        build_server("dev", [Part(unreadable)])
    assert str(exc_info.value).startswith(
        "MCP entry 'dev': toolset 'shop': resource 'ui://app/{version.html' "
        "cannot be served: "
    )


# --- errors of a tool ------------------------------------------------------------


async def test_an_unexpected_exception_goes_to_the_log_only(caplog):
    toolset = Toolset("app", shown_errors=(Refused,))

    @toolset.tool("handwritten", description="Text.", input_schema=NO_ARGUMENTS)
    def handwritten(arguments):
        raise RuntimeError(SECRET)

    @toolset.tool()
    async def typed() -> str:
        raise RuntimeError(SECRET)

    server = build_server("app", [Part(toolset)])
    for name in ("handwritten", "typed"):
        caplog.clear()
        with caplog.at_level(logging.INFO, logger=ENTRY_LOGGER):
            assert await error_text(server, name) == f"Error executing tool {name}"

        [record] = [r for r in caplog.records if r.name == ENTRY_LOGGER]
        assert record.levelno == logging.ERROR
        assert record.getMessage() == (
            f"MCP entry 'app': tool {name!r} raised an unexpected exception"
        )
        assert SECRET in caplog.text


async def test_an_error_in_a_handwritten_schema_does_not_leak(caplog):
    # Not a wrong argument: the schema itself cannot be used.
    schema = {"type": "object", "properties": {"n": {"$ref": f"#/{SECRET}"}}}
    toolset = Toolset("app")
    toolset.tool("find", description="Text.", input_schema=schema)(lambda arguments: {})
    server = build_server("app", [Part(toolset)])

    assert await error_text(server, "find", {"n": 1}) == "Error executing tool find"
    assert SECRET in caplog.text


async def test_the_text_of_an_expected_error_is_shown(caplog):
    class Subclass(Refused):
        pass

    toolset = Toolset("app", shown_errors=(Refused,))

    @toolset.tool("handwritten", description="Text.", input_schema=NO_ARGUMENTS)
    def handwritten(arguments):
        raise Subclass("the month is 1 to 12")

    @toolset.tool()
    def typed() -> str:
        raise ToolError("the shop is closed")

    server = build_server("app", [Part(toolset)])
    with caplog.at_level(logging.WARNING, logger=ENTRY_LOGGER):
        assert await error_text(server, "handwritten") == "the month is 1 to 12"
        # As MCPServer answers it.
        assert await error_text(server, "typed") == (
            "Error executing tool typed: the shop is closed"
        )

    assert not [r for r in caplog.records if r.name == ENTRY_LOGGER]


async def test_the_text_of_an_expected_error_is_not_logged(caplog):
    # It is written for the caller, and quotes the data the caller works with.
    toolset = Toolset("shop")

    @toolset.tool()
    def rename(title: str) -> str:
        raise ToolError(f"there is a page {title!r} already")

    @toolset.resource("app://pages/{number}")
    def page(number: str) -> str:
        raise ResourceError(f"page {number} is locked")

    server = build_server("a", [Part(toolset)])
    with caplog.at_level(logging.DEBUG, logger="fast_domain"):
        text = await error_text(server, "rename", {"title": "secret-title"})
        async with connected_session(server) as (session, _):
            with pytest.raises(MCPError, match="page secret-number is locked"):
                await session.read_resource("app://pages/secret-number")

    assert "secret-title" in text
    ours = [r for r in caplog.records if r.name.startswith("fast_domain")]
    assert [(r.levelno, r.getMessage(), r.exc_info) for r in ours] == [
        (logging.INFO, "MCP entry 'a': tool 'rename' failed", None),
        (logging.INFO, "MCP entry 'a': resource 'app://pages/{number}' failed", None),
    ]


async def test_an_unknown_name_is_logged_escaped_and_cut(caplog):
    toolset = handwritten_toolset()
    toolset.resource("app://x", name="x")(lambda: "")
    server = build_server("a", [Part(toolset)])
    tool, uri = "line\nbreak" + "x" * 200, "app://" + "y" * 200

    with caplog.at_level(logging.INFO, logger=ENTRY_LOGGER):
        async with connected_session(server) as (session, _):
            refused = await session.call_tool(tool, {})
            with pytest.raises(MCPError, match="Unknown resource: app://y"):
                await session.read_resource(uri)

    assert refused.content[0].text == f"Unknown tool: {tool}"
    assert entry_log(caplog) == [
        f"MCP entry 'a': unknown tool {tool[:100]!r}",
        f"MCP entry 'a': unknown resource {uri[:100]!r}",
    ]


def shop_is_open() -> str:
    return "yes"


async def test_argument_errors_writes_the_text_for_wrong_arguments(caplog):
    calls = []

    def argument_errors(name, error):
        calls.append(name)
        return "; ".join(str(e["loc"][0]) for e in error.errors())

    async def find(n: int) -> str:
        return ""

    default, own = Toolset("shop"), Toolset("shop", argument_errors=argument_errors)
    default.tool()(find)
    own.tool()(find)
    arguments = {"n": "secret-value"}

    with caplog.at_level(logging.INFO, logger=ENTRY_LOGGER):
        sdk_text = await error_text(
            build_server("a", [Part(default)]), "find", arguments
        )
        text = await error_text(build_server("a", [Part(own)]), "find", arguments)

    assert "validation error" in sdk_text
    assert (text, calls) == ("n", ["find"])
    records = [r.getMessage() for r in caplog.records if r.name == ENTRY_LOGGER]
    assert records == ["MCP entry 'a': tool 'find' rejected arguments: ['n']"] * 2


async def test_the_log_names_only_the_arguments_that_do_not_fit(caplog):
    toolset = Toolset("shop")

    @toolset.tool()
    def order(amounts: dict[str, int], days: list[int]) -> str:
        return ""

    arguments = {"amounts": {"secret-key": "x"}, "days": ["y", "z"]}
    with caplog.at_level(logging.INFO, logger=ENTRY_LOGGER):
        await error_text(build_server("a", [Part(toolset)]), "order", arguments)

    assert entry_log(caplog) == [
        "MCP entry 'a': tool 'order' rejected arguments: ['amounts', 'days']"
    ]


async def test_an_argument_that_a_typed_tool_does_not_have_is_refused(caplog):
    calls = []

    def argument_errors(name, error):
        return f"{name}: " + "; ".join(
            f"{e['loc'][0]} {e['type']}" for e in error.errors()
        )

    # ``schema`` is a method of pydantic's models, so the SDK renames the field.
    def find(ctx: Context, keyword: str, price_max: int = 0, schema: str = "") -> str:
        calls.append((keyword, price_max, schema))
        return "found"

    default, own = Toolset("shop"), Toolset("shop", argument_errors=argument_errors)
    default.tool()(find)
    own.tool()(find)
    misspelled = {"keyword": "sofa", "price_mx": "secret-value", "ctx": 1}

    with caplog.at_level(logging.INFO, logger=ENTRY_LOGGER):
        sdk_text = await error_text(
            build_server("a", [Part(default)]), "find", misspelled
        )
        text = await error_text(build_server("a", [Part(own)]), "find", misspelled)

    # As the SDK writes the other mistakes in the arguments.
    assert sdk_text.startswith(
        "Error executing tool find: 2 validation errors for findArguments\nprice_mx\n"
    )
    assert text == "find: price_mx extra_forbidden; ctx extra_forbidden"
    assert calls == []
    assert (
        entry_log(caplog)
        == ["MCP entry 'a': tool 'find' rejected arguments: ['ctx', 'price_mx']"] * 2
    )

    async with connected_session(build_server("a", [Part(own)])) as (session, _):
        await session.call_tool("find", {"keyword": "sofa", "price_max": 5})
        await session.call_tool("find", {"keyword": "sofa", "schema": "x"})
        [listed] = (await session.list_tools()).tools
    assert calls == [("sofa", 5, ""), ("sofa", 0, "x")]
    # A client may drop a call that breaks the listed schema without telling why.
    assert "additionalProperties" not in listed.input_schema


async def test_a_misspelled_required_argument_is_named_too():
    def argument_errors(name, error):
        return "; ".join(f"{e['loc'][0]} {e['type']}" for e in error.errors())

    default, own = Toolset("shop"), Toolset("shop", argument_errors=argument_errors)
    for toolset in (default, own):

        @toolset.tool("open_page")
        def find(page_id: str, limit: int = 1) -> str:
            return ""

    arguments = {"pageId": "a"}
    sdk_text = await error_text(
        build_server("a", [Part(default)]), "open_page", arguments
    )
    text = await error_text(build_server("a", [Part(own)]), "open_page", arguments)

    assert text == "page_id missing; pageId extra_forbidden"
    # The SDK names its model after the function, not after the tool.
    assert sdk_text.startswith(
        "Error executing tool open_page: 2 validation errors for findArguments\n"
        "page_id\n  Field required"
    )


async def test_a_tool_without_arguments_refuses_one():
    toolset = Toolset("shop")
    toolset.tool()(shop_is_open)
    server = build_server("a", [Part(toolset)])

    text = await error_text(server, "shop_is_open", {"day": "monday"})

    assert "day\n  Extra inputs are not permitted" in text


async def test_the_names_of_unknown_arguments_are_cut_and_counted(caplog):
    toolset = Toolset("shop")
    toolset.tool()(shop_is_open)
    arguments = {f"{n:03}\n" + "x" * 200: 1 for n in range(50)}

    with caplog.at_level(logging.INFO, logger=ENTRY_LOGGER):
        text = await error_text(
            build_server("a", [Part(toolset)]), "shop_is_open", arguments
        )

    assert "20 validation errors" in text
    [line] = entry_log(caplog)
    names = [name[:100] for name in list(arguments)[:20]]
    assert line == f"MCP entry 'a': tool 'shop_is_open' rejected arguments: {names!r}"


async def test_a_validation_error_inside_a_tool_is_not_an_argument_error():
    from pydantic import TypeAdapter

    toolset = Toolset("shop", argument_errors=lambda name, error: "wrong arguments")

    @toolset.tool()
    def find() -> str:
        return TypeAdapter(int).validate_python(SECRET)

    server = build_server("a", [Part(toolset)])

    assert await error_text(server, "find") == "Error executing tool find"


async def test_an_exception_of_argument_errors_does_not_leak():
    def argument_errors(name, error):
        raise RuntimeError(SECRET)

    toolset = Toolset("shop", argument_errors=argument_errors)

    @toolset.tool()
    def find(n: int) -> str:
        return ""

    server = build_server("a", [Part(toolset)])

    assert await error_text(server, "find", {}) == "Error executing tool find"


# --- around ----------------------------------------------------------------------

_current: ContextVar[str | None] = ContextVar("current", default=None)


async def test_around_is_held_during_calls_and_reads_only():
    events = []

    @contextmanager
    def around():
        token = _current.set("shop")
        events.append("in")
        try:
            yield
        finally:
            events.append("out")
            _current.reset(token)

    toolset = Toolset(
        "shop", argument_errors=lambda name, error: f"around={_current.get()}"
    )

    @toolset.tool("handwritten", description="Text.", input_schema=NO_ARGUMENTS)
    def handwritten(arguments):
        return {"around": _current.get()}

    @toolset.tool()
    async def typed(n: int) -> str:
        return str(_current.get())

    @toolset.resource("app://around")
    def read() -> str:
        return str(_current.get())

    server = build_server("a", [Part(toolset, around=around)])
    async with connected_session(server) as (session, _):
        await session.list_tools()
        await session.list_resources()
        assert events == []
        structured = (await session.call_tool("handwritten", {})).structured_content
        assert structured == {"around": "shop"}
        assert (await session.call_tool("typed", {"n": 1})).content[0].text == "shop"
        wrong = await session.call_tool("typed", {})
        assert wrong.content[0].text == "around=shop"
        read_result = await session.read_resource("app://around")
        assert read_result.contents[0].text == "shop"

    assert events == ["in", "out"] * 4


async def test_a_failing_around_does_not_leak_its_text(caplog):
    @contextmanager
    def around():
        raise RuntimeError(SECRET)
        yield

    toolset = handwritten_toolset("ct", "echo")
    toolset.resource("app://x", name="x")(lambda: "")
    server = build_server("a", [Part(toolset, around=around)])

    async with connected_session(server) as (session, _):
        result = await session.call_tool("echo", {})
        with pytest.raises(MCPError) as exc_info:
            await session.read_resource("app://x")

    assert result.is_error is True
    assert result.content[0].text == "Error executing tool echo"
    assert exc_info.value.error.message == "Error reading resource app://x"
    records = [r for r in caplog.records if r.name == ENTRY_LOGGER]
    assert [(r.levelno, r.getMessage(), str(r.exc_info[1])) for r in records] == [
        (logging.ERROR, f"MCP entry 'a': {what} raised an unexpected exception", SECRET)
        for what in ("tool 'echo'", "resource 'app://x'")
    ]


async def test_around_sees_only_the_errors_that_are_not_answered_inside_it():
    seen = []

    @contextmanager
    def around():
        try:
            yield
        except Exception as exc:
            seen.append(type(exc))
            raise

    toolset = Toolset("shop", shown_errors=(Refused,))

    @toolset.tool("handwritten", description="Text.", input_schema=NO_ARGUMENTS)
    def handwritten(arguments):
        raise Refused("refused")

    @toolset.tool()
    def typed(kind: str) -> str:
        raise {"tool": ToolError, "crash": RuntimeError}[kind]("text")

    @toolset.tool()
    def protocol_error() -> str:
        raise MCPError(-32001, "sign in first")

    @toolset.resource("app://broken")
    def broken() -> str:
        raise RuntimeError(SECRET)

    server = build_server("a", [Part(toolset, around=around)])
    async with connected_session(server) as (session, _):
        for name, arguments in (
            ("handwritten", {}),
            ("typed", {"kind": "tool"}),
            ("typed", {"kind": "crash"}),
            ("typed", {}),
        ):
            assert (await session.call_tool(name, arguments)).is_error is True
        assert seen == []

        with pytest.raises(MCPError) as exc_info:
            await session.call_tool("protocol_error", {})
        assert exc_info.value.error.code == -32001
        with pytest.raises(MCPError):
            await session.read_resource("app://broken")

    assert seen == [MCPError, MCPError]


# --- resources and templates -----------------------------------------------------


def screens_toolset():
    """Two tools with a screen (and its earlier versions), and one without."""
    toolset = Toolset("shop")
    for stem in ("list", "edit"):
        _add_tool_with_a_screen(toolset, stem)
    toolset.tool("pick", meta={"ui": {"visibility": ["app"]}})(lambda: "")
    return toolset


def _add_tool_with_a_screen(toolset, stem):
    uri = f"ui://app/{stem}-2.html"
    toolset.tool(stem, meta={"ui": {"resourceUri": uri}})(lambda: "")

    @toolset.resource(uri, name=stem, mime_type=MCP_APP_MIME_TYPE)
    def now() -> str:
        return f"{stem} now"

    @toolset.resource(f"ui://app/{stem}-{{version}}.html", name=f"{stem} earlier")
    def earlier(version: str) -> str:
        if version == "0":
            raise ResourceNotFoundError("no such version")
        return f"{stem} instead of {version}"


def add_screen(toolset, uri, text):
    toolset.resource(uri, name=text)(lambda: text)


async def read_text(session, uri):
    [content] = (await session.read_resource(uri)).contents
    return content.text


async def test_resources_and_templates_are_listed_and_read():
    server = build_server("app", [Part(screens_toolset())])

    async with connected_session(server) as (session, initialized):
        resources = (await session.list_resources()).resources
        templates = (await session.list_resource_templates()).resource_templates
        now = await session.read_resource("ui://app/list-2.html")
        earlier = await read_text(session, "ui://app/list-1.html")

    assert initialized.capabilities.resources is not None
    assert [str(r.uri) for r in resources] == [
        "ui://app/list-2.html",
        "ui://app/edit-2.html",
    ]
    assert [t.uri_template for t in templates] == [
        "ui://app/list-{version}.html",
        "ui://app/edit-{version}.html",
    ]
    # The SDK would list an empty description for a missing one.
    assert {item.description for item in [*resources, *templates]} == {None}
    assert (now.contents[0].text, now.contents[0].mime_type) == (
        "list now",
        MCP_APP_MIME_TYPE,
    )
    assert earlier == "list instead of 1"


async def test_only_serves_the_named_tools_and_their_screens():
    server = build_server("app", [Part(screens_toolset(), only=("pick", "list"))])

    async with connected_session(server) as (session, _):
        tools = [tool.name for tool in (await session.list_tools()).tools]
        resources = [str(r.uri) for r in (await session.list_resources()).resources]
        templates = (await session.list_resource_templates()).resource_templates
        refused = await session.call_tool("edit", {})
        earlier = await read_text(session, "ui://app/list-1.html")
        for uri in ("ui://app/edit-2.html", "ui://app/edit-1.html"):
            with pytest.raises(MCPError, match="Unknown resource: ui://app/edit"):
                await session.read_resource(uri)

    # In the order of ``only``.
    assert tools == ["pick", "list"]
    assert resources == ["ui://app/list-2.html"]
    assert [t.uri_template for t in templates] == ["ui://app/list-{version}.html"]
    assert refused.is_error and refused.content[0].text == "Unknown tool: edit"
    assert earlier == "list instead of 1"


@pytest.mark.parametrize("protocol", PROTOCOLS)
@pytest.mark.parametrize(
    ("template", "hidden", "answer"),
    [
        # The names of two screens start alike.
        (
            "ui://app/list-{version}.html",
            "ui://app/list-admin-2.html",
            "instead of admin-2",
        ),
        # One template for all the screens.
        ("ui://app/{version}.html", "ui://app/save-2.html", "instead of save-2"),
    ],
)
async def test_a_hidden_screen_is_not_read_through_a_served_template(
    protocol, template, hidden, answer
):
    toolset = Toolset("shop")
    for name, uri in (("list", "ui://app/list-2.html"), ("admin", hidden)):
        toolset.tool(name, meta={"ui": {"resourceUri": uri}})(lambda: "")
        add_screen(toolset, uri, f"{name} screen")
    toolset.resource(template, name="earlier")(lambda version: f"instead of {version}")

    async def texts(**options):
        async with wire(*build_entry("app", [Part(toolset, **options)])) as client:
            found = []
            for uri in ("ui://app/list-2.html", hidden):
                _, body = await client.post(protocol, "resources/read", {"uri": uri})
                found.append(body["result"]["contents"][0]["text"])
            return found

    assert await texts() == ["list screen", "admin screen"]
    assert await texts(only=["list"]) == ["list screen", answer]


async def test_a_tool_reads_only_what_its_entry_serves():
    toolset = Toolset("shop")
    for name in ("shown", "hidden"):
        uri = f"ui://app/{name}.html"
        add_screen(toolset, uri, name)

        @toolset.tool(name, meta={"ui": {"resourceUri": uri}})
        async def read(ctx: Context, uri: str) -> str:
            [content] = await ctx.read_resource(uri)
            return content.content

    everything = build_server("app", [Part(toolset)])
    some = build_server("app", [Part(toolset, only=["shown"])])
    shown, hidden = {"uri": "ui://app/shown.html"}, {"uri": "ui://app/hidden.html"}

    assert (await call(everything, "shown", hidden)).content[0].text == "hidden"
    assert (await call(some, "shown", shown)).content[0].text == "shown"
    assert "Unknown resource: ui://app/hidden.html" in await error_text(
        some, "shown", hidden
    )


async def test_the_resource_methods_exist_only_when_there_is_something_to_list():
    plain = build_server("app", [Part(screens_toolset(), only=("pick",))])
    without_templates = Toolset("app")
    without_templates.resource("app://x", name="x")(lambda: "")

    async with connected_session(plain) as (session, initialized):
        assert initialized.capabilities.resources is None
        with pytest.raises(MCPError) as no_resources:
            await session.read_resource("ui://app/list-2.html")
    async with connected_session(build_server("app", [Part(without_templates)])) as (
        session,
        initialized,
    ):
        assert initialized.capabilities.resources is not None
        with pytest.raises(MCPError) as no_templates:
            await session.list_resource_templates()

    assert no_resources.value.error.code == mcp_types.METHOD_NOT_FOUND
    assert no_templates.value.error.code == mcp_types.METHOD_NOT_FOUND


async def test_the_part_that_owns_a_uri_answers_for_it():
    first, second = Toolset("first"), Toolset("second")

    @first.resource("ui://app/{name}.html")
    def any_view(name: str) -> str:
        if name == "gone":
            raise ResourceNotFoundError("gone from the first")
        return f"template {name}"

    second.resource("ui://app/exact.html", name="exact")(lambda: "exact")
    second.resource("ui://app/{other}.html", name="other")(lambda other: "never")
    server = build_server("app", [Part(first), Part(second)])

    async with connected_session(server) as (session, _):
        assert await read_text(session, "ui://app/exact.html") == "exact"
        assert await read_text(session, "ui://app/x.html") == "template x"
        with pytest.raises(MCPError) as exc_info:
            await session.read_resource("ui://app/gone.html")

    error = exc_info.value.error
    assert (error.code, error.message) == (
        mcp_types.INVALID_PARAMS,
        "gone from the first",
    )


async def test_a_resource_that_raises_does_not_leak_its_text(caplog):
    toolset = Toolset("app")

    @toolset.resource("app://broken")
    def broken() -> str:
        raise RuntimeError(SECRET)

    server = build_server("app", [Part(toolset)])
    async with connected_session(server) as (session, _):
        with pytest.raises(MCPError) as exc_info:
            await session.read_resource("app://broken")

    assert exc_info.value.error.code == mcp_types.INTERNAL_ERROR
    assert SECRET not in str(exc_info.value.error)
    assert SECRET in caplog.text


async def test_the_log_of_a_resource_that_raises_has_no_uri_of_the_caller(caplog):
    toolset = Toolset("app")

    @toolset.resource("app://pages/{number}")
    def page(number: str) -> str:
        raise RuntimeError(SECRET)

    server = build_server("app", [Part(toolset)])
    async with connected_session(server) as (session, _):
        with pytest.raises(MCPError, match="app://pages/number-7"):
            await session.read_resource("app://pages/number-7")

    [record] = [r for r in caplog.records if r.name == ENTRY_LOGGER]
    text = logging.Formatter().format(record)
    assert record.levelno == logging.ERROR
    assert text.startswith(
        "MCP entry 'app': resource 'app://pages/{number}' raised an unexpected "
        "exception\nTraceback"
    )
    assert f"RuntimeError: {SECRET}" in text
    assert "number-7" not in text


async def test_a_resource_reads_its_connection_and_may_return_bytes():
    toolset = Toolset("shop", connection=Client)

    @toolset.resource("app://label/{name}", mime_type="application/x-label")
    async def label(name: str, ctx: Context) -> bytes:
        return f"{ctx.request_context.lifespan_context.label} {name}".encode()

    server = build_server("app", [Part(toolset, connect=connect_to("a"))])
    async with connected_session(server) as (session, _):
        [content] = (await session.read_resource("app://label/x")).contents

    assert (content.blob, content.mime_type) == ("YSB4", "application/x-label")


async def test_connect_and_around_may_be_classes():
    events = []

    class Connection(Client):
        def __init__(self):
            super().__init__("a")

        async def __aenter__(self):
            events.append("open")
            return self

        async def __aexit__(self, *exc_info):
            events.append("close")

    class Around:
        def __enter__(self):
            events.append("in")

        def __exit__(self, *exc_info):
            events.append("out")

    part = Part(typed_toolset(), connect=Connection, around=Around)
    result = await call(build_server("app", [part]), "whose")

    assert json.loads(result.content[0].text)["before"] == "a"
    assert events == ["open", "in", "out", "close"]


async def test_a_typed_tool_sees_the_name_of_its_entry():
    toolset = Toolset("shop")

    @toolset.tool()
    def name(ctx: Context) -> str:
        return ctx.mcp_server.name

    server = build_server("app", [Part(toolset)], title="The app")

    assert (await call(server, "name")).content[0].text == "app"


async def test_a_typed_tool_may_use_the_other_methods_of_its_context():
    toolset = Toolset("app")
    toolset.resource("app://x", name="x")(lambda: "the resource")

    @toolset.tool()
    async def use(ctx: Context) -> str:
        await ctx.notify_tools_changed()
        [content] = await ctx.read_resource("app://x")
        return content.content

    result = await call(build_server("app", [Part(toolset)]), "use")

    assert result.content[0].text == "the resource"


async def test_the_state_a_typed_tool_leaves_with_the_client_is_sealed():
    # As at an MCPServer: a low-level server alone would pass the plain text.
    from mcp.client import Client as McpClient

    toolset = Toolset("app")

    @toolset.tool()
    async def ask(ctx: Context) -> str | mcp_types.InputRequiredResult:
        if ctx.request_state is None:
            return mcp_types.InputRequiredResult(request_state="step 2")
        return ctx.request_state

    async with McpClient(build_server("app", [Part(toolset)])) as client:

        async def ask_again(state=None):
            return await client.session.call_tool(
                "ask", {}, request_state=state, allow_input_required=True
            )

        question = await ask_again()
        answer = await ask_again(question.request_state)
        with pytest.raises(MCPError):
            await ask_again("step 3")

    assert "step 2" not in question.request_state
    assert answer.content[0].text == "step 2"
