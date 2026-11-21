"""Fake downstream ``McpMount.app_factory`` functions for the extra mount tests.

``create_mcpserver_mount`` is the recipe in ``docs/guides/ai/README.md`` for a
server built with ``mcp.server.mcpserver.MCPServer``; the others are probes and
deliberately broken factories.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
from typing import Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from fast_domain.ai.config import McpMount
from fast_domain.ai.principal import get_mcp_principal

# Lifespans of the factory mounts: ``("enter" | "exit", mount name)`` in order.
LIFESPAN_EVENTS: list[tuple[str, str]] = []


def _tracked_lifespan(name: str):
    @contextlib.asynccontextmanager
    async def lifespan():
        LIFESPAN_EVENTS.append(("enter", name))
        try:
            yield
        finally:
            LIFESPAN_EVENTS.append(("exit", name))

    return lifespan()


def create_mcpserver_mount(mount: McpMount):
    """Serve an ``MCPServer`` behind the guard of ``mount`` (the documented recipe)."""
    shop = mount.params["shop"]

    @contextlib.asynccontextmanager
    async def server_lifespan(_server):
        LIFESPAN_EVENTS.append(("enter", mount.name))
        try:
            yield {"shop": shop}
        finally:
            LIFESPAN_EVENTS.append(("exit", mount.name))

    server = MCPServer(
        f"shop-{shop}",
        instructions=f"Instructions for shop {shop}",
        lifespan=server_lifespan,
    )

    @server.resource("shop://name")
    def shop_name() -> str:
        return shop

    @server.tool()
    def whoami(ctx: Context) -> dict[str, str | None]:
        """Return the principal the guard stored for this request."""
        principal = get_mcp_principal(ctx.request_context.request.scope)
        assert principal is not None
        return dataclasses.asdict(principal)

    if mount.params.get("security") == "sdk-default":
        # What the SDK does when no setting is given: loopback hosts only.
        server.streamable_http_app(stateless_http=True, json_response=True)
    else:
        server.streamable_http_app(
            stateless_http=True,
            json_response=True,
            transport_security=TransportSecuritySettings(
                enable_dns_rebinding_protection=False
            ),
        )
    manager = server.session_manager
    return manager.handle_request, manager.run()


def create_probe_mount(mount: McpMount):
    """Answer every request with a JSON description of what the app was given."""

    async def app(scope, receive, send) -> None:
        principal = get_mcp_principal(scope)
        body = json.dumps(
            {
                "mount": mount.name,
                "params": mount.params,
                "method": scope["method"],
                "principal": dataclasses.asdict(principal) if principal else None,
            }
        ).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})

    return app, _tracked_lifespan(mount.name)


def create_failing_mount(mount: McpMount):
    raise ValueError("the shop is not configured")


def create_mount_with_a_failing_lifespan(mount: McpMount):
    app, _ = create_probe_mount(mount)

    @contextlib.asynccontextmanager
    async def lifespan():
        raise RuntimeError("the lifespan cannot start")
        yield

    return app, lifespan()


def create_mount_without_a_pair(mount: McpMount):
    return create_probe_mount(mount)[0]


def create_mount_with_a_plain_lifespan(mount: McpMount):
    app, _ = create_probe_mount(mount)
    return app, object()


def create_mount_with_a_non_callable_app(mount: McpMount):
    _, lifespan = create_probe_mount(mount)
    return "not an app", lifespan


async def create_mount_as_a_coroutine(mount: McpMount):
    return create_probe_mount(mount)


not_a_callable: Any = "not callable"
