"""ASGI auth guard for the mounted MCP app.

FastAPI ``Depends`` only protect ``APIRoute`` instances, not ASGI ``Mount``
sub-apps, so the MCP mount is protected by this thin ASGI wrapper. It reuses the
stream-safe auth resolver from ``fast_domain.auth.streaming`` and applies the
same role requirement as the invoke task endpoints (admin).

When the guard is given a ``McpExternalAuthConfig`` it also accepts an access
token issued by that external IdP (OAuth protected resource). The bundle is
passed in by ``setup_ai_feature``; this module never reads
``config.ai.external_auth`` itself.

Before the guard calls the mounted app it stores the authenticated caller in
``scope["state"]["mcp_principal"]`` (see ``fast_domain.ai.principal``).
"""

from __future__ import annotations

import json

from fast_domain.ai.api import transport_log
from fast_domain.ai.api.guard_log import log_info, loggable
from fast_domain.ai.api.protected_resource import (
    challenge,
    insufficient_scope_challenge,
    invalid_token_challenge,
)
from fast_domain.ai.config import McpExternalAuthConfig
from fast_domain.ai.principal import (
    DEFAULT_MOUNT_NAME,
    MCP_PRINCIPAL_STATE_KEY,
    McpPrincipal,
)

# The MCP mount is gated by the same role the REST task endpoints require.
REQUIRED_ROLE = "admin"


class AuthGuardASGIApp:
    """Wrap an ASGI app with the REST-equivalent auth dependency.

    ``mount_name`` is ``None`` for the default mount at ``config.ai.mount_path``
    and the ``McpMount.name`` of an extra mount; the log lines of an extra mount
    end with ``mount=<name>``. With ``accept_admin_tokens=False`` only an
    external token for ``external_auth`` is accepted: any other credential gets
    ``401`` and is never resolved as a fast-domain token.
    """

    def __init__(
        self,
        app,
        external_auth: McpExternalAuthConfig | None = None,
        *,
        mount_name: str | None = None,
        accept_admin_tokens: bool = True,
    ):
        if not accept_admin_tokens and external_auth is None:
            raise ValueError("accept_admin_tokens=False requires external_auth")
        self.app = app
        self.external_auth = external_auth
        self.mount_name = mount_name
        self.accept_admin_tokens = accept_admin_tokens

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

        principal = await self._authenticate(scope, receive, send)
        if principal is None:
            return

        _set_principal(scope, principal)
        await transport_log.call_with_transport_log(
            self.app, scope, receive, send, mount_name=self.mount_name
        )

    async def _authenticate(self, scope, receive, send) -> McpPrincipal | None:
        """Decide who the caller is. Return ``None`` after sending the rejection."""
        from starlette.requests import Request

        request = Request(scope, receive=receive)

        bearer = None
        if self.external_auth is not None:
            token = _bearer_token(request)
            if token is not None:
                # Imported lazily: PyJWT is needed on the HTTP path only.
                from fast_domain.ai.api.external_auth import classify_bearer

                # The value is decoded once: ``bearer`` also tells the log
                # line of a rejection below.
                bearer = classify_bearer(token)
                # The unverified ``iss`` only selects the path. A token that
                # claims the external issuer is never tried as a fast-domain
                # token, so its result here is final.
                if bearer.issuer == self.external_auth.issuer:
                    return await self._authorize_external(token, send)

        if not self.accept_admin_tokens:
            # The constructor guarantees ``external_auth`` here.
            if bearer is not None:
                _log_unrouted_bearer(bearer, self.mount_name, admin_accepted=False)
            await _send_error(
                send,
                401,
                "Authentication required",
                challenge(self.external_auth),
            )
            return None

        return await self._authorize_admin(request, bearer, send)

    async def _authorize_admin(self, request, bearer, send) -> McpPrincipal | None:
        """Resolve an admin token. Return ``None`` after sending the rejection.

        ``bearer`` is the ``UnverifiedBearer`` of the value, or ``None`` when
        the request has none or the mount has no ``external_auth``.
        """
        from fastapi import HTTPException

        from fast_domain.auth.streaming import resolve_stream_auth_user
        from fast_domain.config import config

        try:
            user = await resolve_stream_auth_user(request, required_role=REQUIRED_ROLE)
        except HTTPException as exc:
            www_authenticate = None
            if exc.status_code == 401 and self.external_auth is not None:
                www_authenticate = challenge(self.external_auth)
                if bearer is not None:
                    _log_unrouted_bearer(bearer, self.mount_name)
            await _send_error(
                send, exc.status_code, str(exc.detail), www_authenticate
            )
            return None

        return McpPrincipal(
            kind="admin",
            issuer=config.auth.access_token_issuer,
            subject=str(user.id),
            mount=self._principal_mount(),
        )

    def _principal_mount(self) -> str:
        return DEFAULT_MOUNT_NAME if self.mount_name is None else self.mount_name

    async def _authorize_external(self, token: str, send) -> McpPrincipal | None:
        """Verify an external token. Return ``None`` after sending the rejection."""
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
            _log_rejection(exc, external_auth, self.mount_name)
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
            return None

        log_info(
            self.mount_name,
            "MCP external token accepted: iss=%s sub=%s",
            external_auth.issuer,
            principal.subject,
        )
        return McpPrincipal(
            kind="external",
            issuer=external_auth.issuer,
            subject=principal.subject,
            mount=self._principal_mount(),
        )


def _set_principal(scope, principal: McpPrincipal) -> None:
    """Store ``principal`` in ``scope["state"]`` for the mounted app.

    The state is replaced by a copy: it may be shared with other requests.
    """
    scope["state"] = {**(scope.get("state") or {}), MCP_PRINCIPAL_STATE_KEY: principal}


def _log_rejection(
    exc, external_auth: McpExternalAuthConfig, mount_name: str | None = None
) -> None:
    """Log why an external token was rejected (INFO; the response is unchanged).

    Never logged: the token, a claim of an unverified token, a raw claim set
    and PyJWT exception text. ``aud`` and ``sub`` are logged only when the
    token's signature was verified.
    """
    from fast_domain.ai.api.external_auth import (
        InvalidExternalTokenError,
        SubjectNotAllowedError,
    )

    if isinstance(exc, InvalidExternalTokenError):
        if exc.detail == "audience":
            log_info(
                mount_name,
                "MCP external token rejected: %s (%s): token aud=%s, "
                "configured resource=%s",
                exc.reason,
                exc.detail,
                loggable(exc.token_audience),
                loggable(external_auth.resource),
            )
        else:
            log_info(
                mount_name,
                "MCP external token rejected: %s (%s)",
                exc.reason,
                exc.detail,
            )
    elif isinstance(exc, SubjectNotAllowedError):
        log_info(
            mount_name,
            "MCP external token rejected: %s (sub=%s)",
            exc.reason,
            loggable(exc.subject),
        )
    else:
        log_info(mount_name, "MCP external token rejected: %s", exc.reason)


def _log_unrouted_bearer(
    bearer, mount_name: str | None = None, *, admin_accepted: bool = True
) -> None:
    """Explain a rejected bearer value that never reached the external path.

    ``bearer`` is the ``UnverifiedBearer`` of the value. Only a category is
    logged, never a claim of the unverified token.
    """
    if not bearer.is_jwt:
        log_info(
            mount_name,
            "MCP bearer token rejected: it is not a JWT; an opaque or "
            "encrypted access token usually means the IdP did not apply the "
            "API audience",
        )
    elif bearer.issuer is not None and mount_name is None:
        log_info(
            mount_name,
            "MCP bearer token rejected: it has another issuer than "
            "config.ai.external_auth.issuer, so it was tried as a fast-domain "
            "token only; compare the issuer with the IdP discovery document "
            "(trailing slash)",
        )
    elif bearer.issuer is not None:
        outcome = (
            "it was tried as a fast-domain token only"
            if admin_accepted
            else "this mount accepts external tokens only"
        )
        log_info(
            mount_name,
            "MCP bearer token rejected: it has another issuer than "
            "external_auth.issuer of this mount, so %s; compare the issuer "
            "with the IdP discovery document (trailing slash)",
            outcome,
        )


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
