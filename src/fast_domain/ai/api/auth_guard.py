"""ASGI auth guard for the mounted MCP app.

FastAPI ``Depends`` only protect ``APIRoute`` instances, not ASGI ``Mount``
sub-apps, so the MCP mount is protected by this thin ASGI wrapper. It reuses the
stream-safe auth resolver from ``fast_domain.auth.streaming`` and applies the
same role requirement as the invoke task endpoints (admin).
"""

from __future__ import annotations

import json

# The MCP mount is gated by the same role the REST task endpoints require.
REQUIRED_ROLE = "admin"


class AuthGuardASGIApp:
    """Wrap an ASGI app with the REST-equivalent auth dependency."""

    def __init__(self, app):
        self.app = app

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
        from fastapi import HTTPException

        from fast_domain.auth.streaming import resolve_stream_auth_user

        try:
            await resolve_stream_auth_user(request, required_role=REQUIRED_ROLE)
        except HTTPException as exc:
            await _send_error(send, exc.status_code, str(exc.detail))
            return

        await self.app(scope, receive, send)


async def _send_error(send, status_code: int, detail: str) -> None:
    body = json.dumps({"detail": detail}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
