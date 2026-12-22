"""Unit tests for ``config.ai.server_factory``: the server of the default mount."""

from __future__ import annotations

from contextlib import asynccontextmanager
from importlib import import_module, reload
from types import SimpleNamespace

import anyio
import pytest

# The ai feature requires the optional `ai` extra (mcp).
pytest.importorskip("mcp")

from mcp import ClientSession
from mcp.shared.memory import create_client_server_memory_streams

from fast_domain.ai.config import AiConfig, server_settings_problems
from fast_domain.ai.registry import mcp_resource, mcp_tool
from fast_domain.ai.server import build_default_server, create_default_mount
from fast_domain.ai.startup import register_ai_tools, validate_server_settings
from fast_domain.config import config
from tests.fixtures.ai_server import NO_ARGUMENTS, connected_session

FACTORIES = "tests.fixtures.ai_server_factories"
FACTORY = f"{FACTORIES}:create_server"

pytestmark = pytest.mark.usefixtures("isolated_registry")


@pytest.fixture
def server_factory(monkeypatch):
    monkeypatch.setattr(config.ai, "server_factory", FACTORY)


@pytest.fixture
def events():
    from tests.fixtures.ai_server_factories import EVENTS

    EVENTS.clear()
    yield EVENTS
    EVENTS.clear()


def test_no_factory_is_set_by_default():
    assert AiConfig().server_factory is None


async def test_without_a_factory_the_registered_tools_are_served():
    mcp_tool("find", "Find.", NO_ARGUMENTS)(lambda arguments: {})

    async with connected_session(build_default_server()) as (session, initialized):
        [tool] = (await session.list_tools()).tools

    assert initialized.server_info.name == "fast-domain-ai"
    assert tool.name == "find"


async def test_the_server_of_the_factory_is_the_default_server(server_factory, events):
    async with connected_session(build_default_server()) as (session, initialized):
        [tool] = (await session.list_tools()).tools
        result = await session.call_tool("shop_name", {})

    assert initialized.server_info.name == "trial"
    assert (tool.name, tool.title) == ("shop_name", "Shop name")
    assert result.content[0].text == "trial"
    assert events == ["build", "open trial", "close trial"]


async def test_every_start_calls_the_factory_again(server_factory, events):
    for _ in range(2):
        _, lifespan = create_default_mount()
        async with lifespan:
            pass

    assert events == ["build", "open trial", "close trial"] * 2


async def test_stdio_serves_the_server_of_the_factory(
    server_factory, events, monkeypatch
):
    from fast_domain.ai import stdio

    async with create_client_server_memory_streams() as (client, server):

        @asynccontextmanager
        async def fake_stdio_server():
            yield server

        monkeypatch.setattr(stdio, "stdio_server", fake_stdio_server)
        async with anyio.create_task_group() as task_group:
            task_group.start_soon(stdio._run_stdio)
            async with ClientSession(client[0], client[1]) as session:
                initialized = await session.initialize()
                result = await session.call_tool("shop_name", {})
            task_group.cancel_scope.cancel()

    assert initialized.server_info.name == "trial"
    assert result.content[0].text == "trial"


# --- a wrong factory -------------------------------------------------------------


@pytest.mark.parametrize("value", ["", "module", ":function", "module:", 7, len])
def test_the_setting_must_name_a_function(value):
    problems = server_settings_problems(AiConfig(server_factory=value))

    assert problems == ["server_factory must be 'package.module:function' or None"]
    with pytest.raises(RuntimeError, match="Invalid config.ai: server_factory must"):
        validate_server_settings(SimpleNamespace(ai=AiConfig(server_factory=value)))


@pytest.mark.parametrize(
    ("factory", "expected"),
    [
        ("tests.fixtures.no_such_module:create", "cannot import the module of"),
        (f"{FACTORIES}:no_such_function", "is not a callable"),
        (f"{FACTORIES}:not_a_callable", "is not a callable"),
        (
            f"{FACTORIES}:create_failing_server",
            "raised ValueError: the shop is not configured",
        ),
        (f"{FACTORIES}:create_server_as_a_coroutine", "not a coroutine function"),
        (f"{FACTORIES}:create_shop_mount", "raised TypeError"),
        (f"{FACTORIES}:create_entry_pair", "build_server returns, got tuple"),
    ],
)
def test_a_factory_that_cannot_be_used_is_refused(monkeypatch, factory, expected):
    monkeypatch.setattr(config.ai, "server_factory", factory)

    with pytest.raises(RuntimeError) as exc_info:
        build_default_server()

    message = str(exc_info.value)
    assert f"config.ai.server_factory {factory!r}" in message
    assert expected in message


def test_an_mcpserver_is_refused(monkeypatch):
    # Its lifespan and handlers are private: only a low-level server is served.
    from mcp.server.mcpserver import MCPServer

    from tests.fixtures import ai_server_factories

    monkeypatch.setattr(
        ai_server_factories, "create_sdk_server", lambda: MCPServer("x"), raising=False
    )
    monkeypatch.setattr(config.ai, "server_factory", f"{FACTORIES}:create_sdk_server")

    with pytest.raises(RuntimeError, match="must return the low-level .* MCPServer"):
        build_default_server()


# --- what @mcp_tool registered ---------------------------------------------------


def test_registered_tools_and_resources_that_nothing_serves_are_refused(
    server_factory,
):
    mcp_tool("forgotten", "Text.", NO_ARGUMENTS)(lambda arguments: {})
    mcp_resource("ui://app/x.html", name="x", mime_type="text/html")(lambda: "")

    with pytest.raises(RuntimeError) as exc_info:
        build_default_server()

    message = str(exc_info.value)
    assert message.startswith("config.ai.server_factory is set, so ")
    assert message.endswith("tool 'forgotten', resource 'ui://app/x.html'")


def test_a_tool_that_the_factory_registers_is_refused_too(monkeypatch):
    monkeypatch.setattr(
        config.ai, "server_factory", f"{FACTORIES}:create_server_that_registers"
    )

    with pytest.raises(RuntimeError, match="tool 'late_tool'"):
        build_default_server()


@pytest.mark.parametrize(
    ("setting", "module", "tool"),
    [
        ("expose_builtin_task_log_tools", "task_logs", "list_task_logs"),
        ("expose_builtin_error_log_tools", "error_logs", "list_error_logs"),
    ],
)
def test_the_error_for_a_built_in_tool_names_its_setting(
    server_factory, monkeypatch, setting, module, tool
):
    monkeypatch.setattr(config.ai, "expose_builtin_task_log_tools", False)
    monkeypatch.setattr(config.ai, "expose_builtin_error_log_tools", False)
    monkeypatch.setattr(config.ai, setting, True)
    monkeypatch.setattr(config.errorlog, "enable", True)
    register_ai_tools(config)
    reload(import_module(f"fast_domain.ai.tools.{module}"))

    with pytest.raises(RuntimeError) as exc_info:
        build_default_server()

    expected = f"tool {tool!r} (built-in: set config.ai.{setting} = False)"
    assert expected in str(exc_info.value)


# --- instructions ----------------------------------------------------------------


def test_the_configured_instructions_go_to_the_server_of_the_factory(
    server_factory, monkeypatch
):
    assert build_default_server().instructions is None

    monkeypatch.setattr(config.ai, "instructions", "Answer from the tools only.")
    assert build_default_server().instructions == "Answer from the tools only."


def test_the_instructions_of_the_factory_are_kept(monkeypatch):
    monkeypatch.setattr(
        config.ai, "server_factory", f"{FACTORIES}:create_server_with_instructions"
    )
    assert build_default_server().instructions == "The factory's instructions."

    # The same text in both places is not a conflict.
    monkeypatch.setattr(config.ai, "instructions", "The factory's instructions.")
    assert build_default_server().instructions == "The factory's instructions."


def test_two_different_instructions_are_refused(monkeypatch):
    monkeypatch.setattr(
        config.ai, "server_factory", f"{FACTORIES}:create_server_with_instructions"
    )
    monkeypatch.setattr(config.ai, "instructions", "Other instructions.")

    with pytest.raises(RuntimeError, match="config.ai.instructions differs from"):
        build_default_server()
