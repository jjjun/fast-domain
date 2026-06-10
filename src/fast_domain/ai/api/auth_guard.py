"""ASGI auth guard for the mounted MCP app.

FastAPI ``Depends`` only protect ``APIRoute`` instances, not ASGI ``Mount``
sub-apps, so the MCP mount is protected by this thin ASGI wrapper. It reuses the
same JWT strategy and user manager the REST API uses, and applies the same role
requirement as the invoke task endpoints (admin).

The user is resolved through the app's ``get_async_db_session`` dependency
override when one is present (so tests sharing a rolled-back transaction work),
otherwise through a fresh repom-managed async session (production path).
"""

from __future__ import annotations

import contextlib
import json
from typing import Any, AsyncIterator

# The MCP mount is gated by the same role the REST task endpoints require.
REQUIRED_ROLE = "admin"


def _extract_token(request) -> str | None:
    """Extract a bearer or cookie token honoring the configured transports."""
    from fast_domain.config import config

    auth_config = config.auth

    if auth_config.enable_bearer:
        header = request.headers.get("authorization")
        if header and header.lower().startswith("bearer "):
            return header[len("bearer ") :].strip()

    if auth_config.enable_cookie:
        cookie_token = request.cookies.get(auth_config.cookie_name)
        if cookie_token:
            return cookie_token

    return None


@contextlib.asynccontextmanager
async def _session_for_scope(scope) -> AsyncIterator[Any]:
    """Yield an async session, preferring the app's test override if present."""
    from repom.database import _db_manager, get_async_db_session

    app = scope.get("app")
    overrides = getattr(app, "dependency_overrides", None) or {}
    override = overrides.get(get_async_db_session)

    if override is not None:
        gen = override()
        try:
            yield await anext(gen)
        finally:
            with contextlib.suppress(Exception):
                await gen.aclose()
    else:
        async with _db_manager.get_async_session() as session:
            yield session


async def _resolve_user(request, scope) -> Any | None:
    """Resolve the authenticated user from the request, or None."""
    from fastapi_users_db_sqlalchemy import SQLAlchemyUserDatabase

    from fast_domain.auth._config import load_auth_config_or_default
    from fast_domain.auth.backend import get_jwt_strategy
    from fast_domain.auth.config import DEFAULT_AUTH_SECRET_KEY
    from fast_domain.auth.manager import UserManager, get_password_helper
    from fast_domain.auth.models import User

    token = _extract_token(request)
    if not token:
        return None

    strategy = get_jwt_strategy()
    runtime = load_auth_config_or_default()
    secret = (
        runtime.auth.get_runtime_secret_key(exec_env=runtime.exec_env)
        or DEFAULT_AUTH_SECRET_KEY
    )

    async with _session_for_scope(scope) as session:
        user_db = SQLAlchemyUserDatabase(session, User)
        user_manager = UserManager(
            user_db,
            reset_password_token_secret=secret,
            verification_token_secret=secret,
            password_helper=get_password_helper(),
        )
        return await strategy.read_token(token, user_manager)


class AuthGuardASGIApp:
    """Wrap an ASGI app with the REST-equivalent auth dependency."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        from fast_domain.config import config

        # Auth enforcement mirrors the rest of the app: only enforce when the
        # auth feature is enabled.
        if not config.auth.enable:
            await self.app(scope, receive, send)
            return

        from starlette.requests import Request

        request = Request(scope, receive=receive)
        user = await _resolve_user(request, scope)

        if user is None or not getattr(user, "is_active", False):
            await _send_error(send, 401, "Authentication required")
            return
        if not user.has_role(REQUIRED_ROLE):
            await _send_error(
                send, 403, f"Insufficient permissions. Required role: {REQUIRED_ROLE}"
            )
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
