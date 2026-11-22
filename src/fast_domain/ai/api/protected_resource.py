"""OAuth protected resource metadata (RFC 9728) for an MCP mount.

Used only for a mount that has an ``external_auth`` bundle:
``config.ai.external_auth`` for the default mount, ``McpMount.external_auth`` for
an extra one. Every function receives the ``McpExternalAuthConfig`` of the mount
it describes; none reads ``config.ai``.
The metadata document is written directly (four fields) instead of going
through the MCP SDK auth models.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from starlette.requests import Request
from starlette.responses import JSONResponse

from fast_domain.ai.config import McpExternalAuthConfig

WELL_KNOWN_PREFIX = "/.well-known/oauth-protected-resource"
METADATA_CACHE_CONTROL = "public, max-age=300"


def metadata_path(external_auth: McpExternalAuthConfig) -> str:
    """Route path of the metadata document (RFC 9728 section 3.1).

    The well-known prefix is inserted before the path component of
    ``resource``. The root path is never served: it would be ambiguous once
    more than one mount exists.
    """
    return f"{WELL_KNOWN_PREFIX}{urlsplit(external_auth.resource).path}"


def public_paths(external_auth: McpExternalAuthConfig) -> tuple[str, str]:
    """Paths a forwarder must pass: the MCP path and the metadata path."""
    return urlsplit(external_auth.resource).path, metadata_path(external_auth)


def metadata_url(external_auth: McpExternalAuthConfig) -> str:
    """Public metadata URL used in ``WWW-Authenticate`` challenges."""
    parts = urlsplit(external_auth.resource)
    return f"{parts.scheme}://{parts.netloc}{metadata_path(external_auth)}"


def build_metadata(external_auth: McpExternalAuthConfig) -> dict[str, Any]:
    metadata: dict[str, Any] = {
        "resource": external_auth.resource,
        "authorization_servers": [external_auth.issuer],
        "bearer_methods_supported": ["header"],
    }
    scopes_supported = external_auth.effective_scopes_supported()
    if scopes_supported:
        metadata["scopes_supported"] = scopes_supported
    return metadata


def challenge(external_auth: McpExternalAuthConfig) -> str:
    """``WWW-Authenticate`` value for a request without a usable credential."""
    value = f'Bearer resource_metadata="{metadata_url(external_auth)}"'
    if external_auth.required_scopes:
        value += f', scope="{" ".join(external_auth.required_scopes)}"'
    return value


def invalid_token_challenge(external_auth: McpExternalAuthConfig) -> str:
    return (
        'Bearer error="invalid_token", '
        f'resource_metadata="{metadata_url(external_auth)}"'
    )


def insufficient_scope_challenge(external_auth: McpExternalAuthConfig) -> str:
    return (
        'Bearer error="insufficient_scope", '
        f'scope="{" ".join(external_auth.required_scopes)}", '
        f'resource_metadata="{metadata_url(external_auth)}"'
    )


def register_metadata_route(app: Any, external_auth: McpExternalAuthConfig) -> None:
    """Add the unauthenticated metadata route to ``app`` (idempotent)."""
    path = metadata_path(external_auth)
    for route in app.router.routes:
        if getattr(route, "path", None) == path:
            return

    async def protected_resource_metadata(_request: Request) -> JSONResponse:
        return JSONResponse(
            build_metadata(external_auth),
            headers={"Cache-Control": METADATA_CACHE_CONTROL},
        )

    app.add_route(
        path,
        protected_resource_metadata,
        methods=["GET"],
        include_in_schema=False,
    )
