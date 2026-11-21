"""Log why the MCP transport answered an authorized request with a 4xx.

The streamable HTTP transport of the ``mcp`` SDK writes the reason of a ``400``,
``406`` or ``415`` only into the response body, and the access log shows only the
status. ``call_with_transport_log`` runs the MCP app unchanged and logs one INFO
line for each such response (see "Transport error log lines" in
``docs/guides/ai/README.md``). The guard's own ``401`` / ``403`` / ``503``
answers never reach the app and are not logged here.
"""

from __future__ import annotations

import json
import re

from fast_domain.ai.api.auth_guard import _log_info, _loggable, logger
from fast_domain.ai.principal import DEFAULT_MOUNT_NAME, get_mcp_principal

# Request body bytes copied for the label. The app still reads every byte.
MAX_REQUEST_BODY_BYTES = 65536

# Response body bytes copied from a 4xx. The transport's errors are far smaller.
MAX_RESPONSE_BODY_BYTES = 4096

# Length of the plain-text fallback for the detail.
MAX_DETAIL_BYTES = 200

# pydantic puts ``input_value=<repr>, input_type=<type>]`` into a validation error.
# The value can contain ``, input_type=`` itself, so the match runs to the last
# one on the line, and to the end of the line when a cut dropped the rest.
_INPUT_VALUE = re.compile(
    r"input_value=(?:.*(?=, input_type=[^\]\n]*\]$)|.*)", re.MULTILINE
)


async def call_with_transport_log(app, scope, receive, send) -> None:
    """Run ``app`` and log its 4xx answer once, after the last body chunk.

    ``receive`` and ``send`` messages are passed on unchanged and in order. The
    wrapper never calls ``receive`` itself, so it never reads the body for the app.
    """
    request_body = bytearray()
    request_size = 0
    status = 0
    response_body = bytearray()

    async def observed_receive():
        nonlocal request_size
        message = await receive()
        if message["type"] == "http.request":
            chunk = message.get("body", b"")
            request_size += len(chunk)
            room = MAX_REQUEST_BODY_BYTES - len(request_body)
            if room > 0:
                request_body.extend(chunk[:room])
        return message

    async def observed_send(message) -> None:
        nonlocal status
        if message["type"] == "http.response.start":
            status = message["status"]
        elif message["type"] == "http.response.body" and 400 <= status < 500:
            chunk = message.get("body", b"")
            room = MAX_RESPONSE_BODY_BYTES - len(response_body)
            if room > 0:
                response_body.extend(chunk[:room])
        await send(message)
        if (
            message["type"] == "http.response.body"
            and not message.get("more_body", False)
            and 400 <= status < 500
        ):
            answered, status = status, 0
            try:
                _log_transport_error(
                    scope,
                    answered,
                    describe_request(
                        bytes(request_body), request_size > MAX_REQUEST_BODY_BYTES
                    ),
                    describe_detail(bytes(response_body)),
                )
            except Exception:
                # Observing must never change the response.
                logger.debug("Could not log an MCP transport error", exc_info=True)

    await app(scope, observed_receive, observed_send)


def describe_request(body: bytes, over_limit: bool) -> str:
    """Name the JSON-RPC message in a copied request body.

    Only the method name is returned, never ``params``, ``id`` or any other part.
    """
    if over_limit:
        return f"body over {MAX_REQUEST_BODY_BYTES} bytes"
    try:
        message = json.loads(body)
    except (ValueError, RecursionError):
        return "unparsed body"
    if isinstance(message, list):
        return f"batch of {len(message)}"
    if isinstance(message, dict):
        method = message.get("method")
        if isinstance(method, str):
            return method
        if "result" in message or "error" in message:
            return "response"
    return "unknown message"


def describe_detail(body: bytes) -> str:
    """Read the reason out of a copied response body, without input values."""
    try:
        payload = json.loads(body)
    except (ValueError, RecursionError):
        payload = None
    detail = None
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            detail = error["message"]
        elif isinstance(payload.get("detail"), str):
            detail = payload["detail"]
    if detail is None:
        detail = body[:MAX_DETAIL_BYTES].decode("utf-8", errors="replace")
    return redact_input_values(detail)


def redact_input_values(text: str) -> str:
    """Replace the input values that pydantic puts into a validation error."""
    return _INPUT_VALUE.sub("input_value=<redacted>", text)


def _header(scope, name: bytes) -> str | None:
    for key, value in scope.get("headers", ()):
        if key == name:
            return value.decode("latin-1")
    return None


def _extra_mount_name(scope) -> str | None:
    """Name of the extra mount that served ``scope``; ``None`` for the default mount.

    Read from the principal the guard stores before it calls the app. The line
    of an extra mount ends with ``mount=<name>``.
    """
    principal = get_mcp_principal(scope)
    if principal is None or principal.mount == DEFAULT_MOUNT_NAME:
        return None
    return principal.mount


def _log_transport_error(scope, status: int, rpc: str, detail: str) -> None:
    # The session id value is never logged, only whether the header was sent.
    session_id = "present" if _header(scope, b"mcp-session-id") is not None else "absent"
    _log_info(
        _extra_mount_name(scope),
        "MCP transport answered %s to %s: %s; protocol_version=%s, accept=%s, "
        "content_type=%s, session_id=%s",
        status,
        _loggable(rpc),
        _loggable(detail),
        _loggable(_header(scope, b"mcp-protocol-version")),
        _loggable(_header(scope, b"accept")),
        _loggable(_header(scope, b"content-type")),
        session_id,
    )
