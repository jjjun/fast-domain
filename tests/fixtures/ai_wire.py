"""Raw MCP requests to one server, the way a mount serves it, without the mount.

``Wire`` posts JSON-RPC bodies to an ASGI app of the streamable HTTP transport,
in both generations of the protocol, and returns the raw answers. Nothing leaves
the process. Import this module after ``pytest.importorskip("mcp")``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types.version import LATEST_HANDSHAKE_VERSION, LATEST_MODERN_VERSION

# The one with the ``initialize`` handshake, and the one without.
PROTOCOLS = (LATEST_HANDSHAKE_VERSION, LATEST_MODERN_VERSION)

_ENVELOPE = {
    "io.modelcontextprotocol/protocolVersion": LATEST_MODERN_VERSION,
    "io.modelcontextprotocol/clientCapabilities": {},
    "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "1.0"},
}


class Wire:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def post(
        self, protocol: str, method: str, params: dict[str, Any] | None = None
    ) -> tuple[int, dict[str, Any]]:
        """Send one request; return the HTTP status and the JSON body."""
        params = dict(params or {})
        headers = {
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": protocol,
        }
        if protocol == LATEST_MODERN_VERSION:
            headers["Mcp-Method"] = method
            name = {"tools/call": "name", "resources/read": "uri"}.get(method)
            if name is not None:
                headers["Mcp-Name"] = params[name]
            params["_meta"] = _ENVELOPE
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        response = await self._client.post("/", json=body, headers=headers)
        return response.status_code, response.json()


@asynccontextmanager
async def wire(
    asgi_app: Any, lifespan: AbstractAsyncContextManager[Any]
) -> AsyncIterator[Wire]:
    """Serve the pair of an ``McpMount.app_factory`` while the block runs."""
    transport = httpx.ASGITransport(app=asgi_app)
    async with (
        lifespan,
        httpx.AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        yield Wire(client)


def sdk_mount(server: MCPServer) -> tuple[Any, AbstractAsyncContextManager[Any]]:
    """The pair for an ``MCPServer``: the recipe of the AI guide."""
    server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        ),
    )
    manager = server.session_manager
    return manager.handle_request, manager.run()
