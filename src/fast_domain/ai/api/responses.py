"""The JSON responses that the MCP mounts send without calling the mounted app.

The auth guard (``auth_guard.py``) rejects a request with ``send_detail``, and
the slot of a mount whose lifespan is not running (``mounts.py``) answers
``503`` with ``send_json``. Both write the same headers.
"""

from __future__ import annotations

import json


async def send_json(
    send, status_code: int, body: bytes, www_authenticate: str | None = None
) -> None:
    """Send a complete ``application/json`` response with ``body`` as is."""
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


async def send_detail(
    send, status_code: int, detail: str, www_authenticate: str | None = None
) -> None:
    """Send ``{"detail": detail}`` as ``json.dumps`` writes it."""
    body = json.dumps({"detail": detail}).encode()
    await send_json(send, status_code, body, www_authenticate)
