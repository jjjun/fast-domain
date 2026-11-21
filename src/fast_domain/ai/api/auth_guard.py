"""ASGI auth guard for the mounted MCP app.

FastAPI ``Depends`` only protect ``APIRoute`` instances, not ASGI ``Mount``
sub-apps, so the MCP mount is protected by this thin ASGI wrapper. It reuses the
stream-safe auth resolver from ``fast_domain.auth.streaming`` and applies the
same role requirement as the invoke task endpoints (admin).

When the guard is given a ``McpExternalAuthConfig`` it also accepts an access
token issued by that external IdP (OAuth protected resource). The bundle is
passed in by ``setup_ai_feature``; this module never reads
``config.ai.external_auth`` itself.
"""

from __future__ import annotations

import json

from fast_domain import get_fast_domain_logger
from fast_domain.ai.api.protected_resource import (
    challenge,
    insufficient_scope_challenge,
    invalid_token_challenge,
)
from fast_domain.ai.config import McpExternalAuthConfig

logger = get_fast_domain_logger(__name__)

# The MCP mount is gated by the same role the REST task endpoints require.
REQUIRED_ROLE = "admin"


class AuthGuardASGIApp:
    """Wrap an ASGI app with the REST-equivalent auth dependency."""

    def __init__(self, app, external_auth: McpExternalAuthConfig | None = None):
        self.app = app
        self.external_auth = external_auth

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "websocket":
            message = await receive()
            if message["type"] == "websocket.connect":
                await send({"type": "websocket.close", "code": 1008})
            return

        if scope["type"] != "http":
            return

        from fast_domain.config import config

        if not config.auth.enable:
            await _send_error(send, 503, "Authentication is unavailable")
            return

        from starlette.requests import Request

        request = Request(scope, receive=receive)

        if self.external_auth is not None:
            token = _bearer_token(request)
            if token is not None:
                # Imported lazily: PyJWT is needed on the HTTP path only.
                from fast_domain.ai.api.external_auth import peek_issuer

                # The unverified ``iss`` only selects the path. A token that
                # claims the external issuer is never tried as a fast-domain
                # token, so its result here is final.
                if peek_issuer(token) == self.external_auth.issuer:
                    if await self._authorize_external(token, send):
                        await self.app(scope, receive, send)
                    return

        from fastapi import HTTPException

        from fast_domain.auth.streaming import resolve_stream_auth_user

        try:
            await resolve_stream_auth_user(request, required_role=REQUIRED_ROLE)
        except HTTPException as exc:
            www_authenticate = None
            if exc.status_code == 401 and self.external_auth is not None:
                www_authenticate = challenge(self.external_auth)
            await _send_error(
                send, exc.status_code, str(exc.detail), www_authenticate
            )
            return

        await self.app(scope, receive, send)

    async def _authorize_external(self, token: str, send) -> bool:
        """Verify an external token. Return False after sending the rejection."""
        from fast_domain.ai.api.external_auth import (
            ExternalAuthError,
            InsufficientScopeError,
            InvalidExternalTokenError,
            SubjectNotAllowedError,
            VerificationUnavailableError,
            verify_external_token,
        )

        external_auth = self.external_auth
        try:
            principal = await verify_external_token(token, external_auth)
        except ExternalAuthError as exc:
            # Only the reason category is logged, never token content.
            logger.info("MCP external token rejected: %s", exc.reason)
            if isinstance(exc, InvalidExternalTokenError):
                await _send_error(
                    send,
                    401,
                    "Invalid access token",
                    invalid_token_challenge(external_auth),
                )
            elif isinstance(exc, SubjectNotAllowedError):
                await _send_error(send, 403, "Subject is not allowed")
            elif isinstance(exc, InsufficientScopeError):
                await _send_error(
                    send,
                    403,
                    "Insufficient scope",
                    insufficient_scope_challenge(external_auth),
                )
            elif isinstance(exc, VerificationUnavailableError):
                await _send_error(send, 503, "Token verification is unavailable")
            else:
                raise
            return False

        logger.info(
            "MCP external token accepted: iss=%s sub=%s",
            external_auth.issuer,
            principal.subject,
        )
        return True


def _bearer_token(request) -> str | None:
    """Read ``Authorization: Bearer <token>`` regardless of ``enable_bearer``.

    ``config.auth.enable_bearer`` governs fast-domain tokens only.
    """
    header = request.headers.get("authorization")
    if header and header.lower().startswith("bearer "):
        return header[len("bearer ") :].strip() or None
    return None


async def _send_error(
    send, status_code: int, detail: str, www_authenticate: str | None = None
) -> None:
    body = json.dumps({"detail": detail}).encode()
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode()),
    ]
    if www_authenticate is not None:
        headers.append((b"www-authenticate", www_authenticate.encode()))
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": headers,
        }
    )
    await send({"type": "http.response.body", "body": body})
