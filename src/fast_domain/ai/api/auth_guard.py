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

from fast_domain import get_fast_domain_logger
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

logger = get_fast_domain_logger(__name__)

# The MCP mount is gated by the same role the REST task endpoints require.
REQUIRED_ROLE = "admin"

# Values taken from a verified token are logged with repr, cut to this length.
MAX_LOGGED_VALUE_LENGTH = 200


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

        # Imported lazily: transport_log reuses this module's logger and _loggable.
        from fast_domain.ai.api.transport_log import call_with_transport_log
        from fast_domain.config import config

        if not config.auth.enable:
            await _send_error(send, 503, "Authentication is unavailable")
            return

        from starlette.requests import Request

        request = Request(scope, receive=receive)

        token = None
        if self.external_auth is not None:
            token = _bearer_token(request)
            if token is not None:
                # Imported lazily: PyJWT is needed on the HTTP path only.
                from fast_domain.ai.api.external_auth import peek_issuer

                # The unverified ``iss`` only selects the path. A token that
                # claims the external issuer is never tried as a fast-domain
                # token, so its result here is final.
                if peek_issuer(token) == self.external_auth.issuer:
                    principal = await self._authorize_external(token, send)
                    if principal is not None:
                        _set_principal(scope, principal)
                        await call_with_transport_log(self.app, scope, receive, send)
                    return

        if not self.accept_admin_tokens:
            # The constructor guarantees ``external_auth`` here.
            if token is not None:
                _log_unrouted_bearer(token, self.mount_name, admin_accepted=False)
            await _send_error(
                send,
                401,
                "Authentication required",
                challenge(self.external_auth),
            )
            return

        from fastapi import HTTPException

        from fast_domain.auth.streaming import resolve_stream_auth_user

        try:
            user = await resolve_stream_auth_user(request, required_role=REQUIRED_ROLE)
        except HTTPException as exc:
            www_authenticate = None
            if exc.status_code == 401 and self.external_auth is not None:
                www_authenticate = challenge(self.external_auth)
                if token is not None:
                    _log_unrouted_bearer(token, self.mount_name)
            await _send_error(
                send, exc.status_code, str(exc.detail), www_authenticate
            )
            return

        _set_principal(
            scope,
            McpPrincipal(
                kind="admin",
                issuer=config.auth.access_token_issuer,
                subject=str(user.id),
                mount=self._principal_mount(),
            ),
        )
        await call_with_transport_log(self.app, scope, receive, send)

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

        _log_info(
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


def _log_info(mount_name: str | None, message: str, *args) -> None:
    """Log an INFO line; an extra mount's lines end with ``mount=<name>``."""
    if mount_name is None:
        logger.info(message, *args)
    else:
        logger.info(message + " mount=%s", *args, mount_name)


def _loggable(value) -> str:
    """``repr`` of a value from a verified token, at most 200 characters.

    ``repr`` escapes newlines and other control characters, so a value cannot
    forge a log line.
    """
    text = repr(value)
    if len(text) <= MAX_LOGGED_VALUE_LENGTH:
        return text
    return text[: MAX_LOGGED_VALUE_LENGTH - 3] + "..."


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
            _log_info(
                mount_name,
                "MCP external token rejected: %s (%s): token aud=%s, "
                "configured resource=%s",
                exc.reason,
                exc.detail,
                _loggable(exc.token_audience),
                _loggable(external_auth.resource),
            )
        else:
            _log_info(
                mount_name,
                "MCP external token rejected: %s (%s)",
                exc.reason,
                exc.detail,
            )
    elif isinstance(exc, SubjectNotAllowedError):
        _log_info(
            mount_name,
            "MCP external token rejected: %s (sub=%s)",
            exc.reason,
            _loggable(exc.subject),
        )
    else:
        _log_info(mount_name, "MCP external token rejected: %s", exc.reason)


def _log_unrouted_bearer(
    token: str, mount_name: str | None = None, *, admin_accepted: bool = True
) -> None:
    """Explain a rejected bearer value that never reached the external path.

    Only a category is logged, never a claim of the unverified token.
    """
    # Imported lazily: PyJWT is needed on the HTTP path only.
    from fast_domain.ai.api.external_auth import unrouted_bearer_kind

    kind = unrouted_bearer_kind(token)
    if kind == "not_jwt":
        _log_info(
            mount_name,
            "MCP bearer token rejected: it is not a JWT; an opaque or "
            "encrypted access token usually means the IdP did not apply the "
            "API audience",
        )
    elif kind == "other_issuer" and mount_name is None:
        _log_info(
            mount_name,
            "MCP bearer token rejected: it has another issuer than "
            "config.ai.external_auth.issuer, so it was tried as a fast-domain "
            "token only; compare the issuer with the IdP discovery document "
            "(trailing slash)",
        )
    elif kind == "other_issuer":
        outcome = (
            "it was tried as a fast-domain token only"
            if admin_accepted
            else "this mount accepts external tokens only"
        )
        _log_info(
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
