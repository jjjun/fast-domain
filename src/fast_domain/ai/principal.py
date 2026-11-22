"""Who is calling an MCP mount: the principal the guard hands to the mounted app.

After the guard has authenticated a request it writes an ``McpPrincipal`` into
``scope["state"]["mcp_principal"]`` before it calls the mounted app. The MCP SDK
passes the HTTP request to a handler (``ServerRequestContext.request`` in a
low-level server, ``ctx.request_context.request`` in an ``MCPServer`` tool), so a
tool or a server reads it with ``get_mcp_principal(request.scope)``.

This module has no dependency on the ``mcp`` library or on the HTTP stack, so it
is safe to import from ``fast_domain.ai`` and from downstream tool code.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Mapping

# ``McpPrincipal.mount`` of a request that went through ``config.ai.mount_path``.
DEFAULT_MOUNT_NAME = "default"

MCP_PRINCIPAL_STATE_KEY = "mcp_principal"


@dataclass(frozen=True)
class McpPrincipal:
    """The authenticated caller of one request.

    ``kind`` is ``"external"`` for a token verified against the mount's
    ``McpExternalAuthConfig`` (``issuer`` and ``subject`` are its ``iss`` and
    ``sub``) and ``"admin"`` for a fast-domain admin token (``issuer`` is
    ``config.auth.access_token_issuer``, which may be ``None``, and ``subject``
    is the user id). ``mount`` is the ``McpMount.name``, or ``"default"`` for the
    mount at ``config.ai.mount_path``. No ``auth_users`` row is read or written
    for an external principal.
    """

    kind: Literal["external", "admin"]
    issuer: str | None
    subject: str
    mount: str


def get_mcp_principal(scope: Mapping[str, Any]) -> McpPrincipal | None:
    """Return the principal the guard stored in an ASGI ``scope``, if any."""
    state = scope.get("state")
    if not isinstance(state, Mapping):
        return None
    principal = state.get(MCP_PRINCIPAL_STATE_KEY)
    return principal if isinstance(principal, McpPrincipal) else None
