"""Fake downstream factories built on ``fast_domain.ai.entry``.

The ones without an argument are for ``config.ai.server_factory``, and
``create_shop_mount`` is a ``McpMount.app_factory``. Both serve ``SHOP_TOOLS``,
each with its own connection. Import this module after
``pytest.importorskip("mcp")``.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass

from mcp.server.mcpserver import Context

from fast_domain.ai.config import McpMount
from fast_domain.ai.entry import Part, build_entry, build_server
from fast_domain.ai.toolset import Toolset

# What the factories did: ``"build"``, ``"open <shop>"`` and ``"close <shop>"``.
EVENTS: list[str] = []


@dataclass
class ShopClient:
    shop: str


SHOP_TOOLS = Toolset("shop", connection=ShopClient)


@SHOP_TOOLS.tool(title="Shop name")
async def shop_name(ctx: Context) -> str:
    """The shop that this entry is connected to."""
    return ctx.request_context.lifespan_context.shop


def _connect(shop: str):
    @contextlib.asynccontextmanager
    async def connect():
        EVENTS.append(f"open {shop}")
        try:
            yield ShopClient(shop)
        finally:
            EVENTS.append(f"close {shop}")

    return connect


def create_server():
    """A ``config.ai.server_factory``."""
    EVENTS.append("build")
    return build_server("trial", [Part(SHOP_TOOLS, connect=_connect("trial"))])


def create_server_with_instructions():
    return build_server(
        "trial",
        [Part(SHOP_TOOLS, connect=_connect("trial"))],
        instructions="The factory's instructions.",
    )


def create_server_that_registers():
    """Registers a tool for the default mount while it runs, as an import may."""
    from fast_domain.ai.registry import mcp_tool

    mcp_tool("late_tool", "Late.", {"type": "object"})(lambda arguments: {})
    return create_server()


def create_shop_mount(mount: McpMount):
    """A ``McpMount.app_factory``."""
    shop = mount.params["shop"]
    return build_entry(
        mount.name,
        [Part(SHOP_TOOLS, connect=_connect(shop))],
        instructions=f"The shop {shop}.",
    )


def create_entry_pair():
    return build_entry("trial", [Part(SHOP_TOOLS, connect=_connect("trial"))])


def create_failing_server():
    raise ValueError("the shop is not configured")


async def create_server_as_a_coroutine():
    return create_server()


not_a_callable = "a string"
