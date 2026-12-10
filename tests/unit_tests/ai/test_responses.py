"""The JSON responses of the guard and of a stopped mount (``api/responses.py``)."""

from __future__ import annotations

import pytest

# Importing fast_domain.ai.api.* initializes the package that imports the MCP SDK.
pytest.importorskip("mcp")

from fast_domain.ai.api.mounts import MountSlot
from fast_domain.ai.api.responses import send_detail, send_json


async def _sent(call) -> list[dict]:
    sent: list[dict] = []

    async def send(message):
        sent.append(message)

    await call(send)
    return sent


async def test_send_json_sends_the_body_as_is_with_the_three_headers():
    body = b'{"a":1}'

    sent = await _sent(lambda send: send_json(send, 401, body, 'Bearer realm="x"'))

    assert sent == [
        {
            "type": "http.response.start",
            "status": 401,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", b"7"),
                (b"www-authenticate", b'Bearer realm="x"'),
            ],
        },
        {"type": "http.response.body", "body": body},
    ]


async def test_send_json_without_a_challenge_has_no_www_authenticate():
    sent = await _sent(lambda send: send_json(send, 503, b"{}"))

    assert sent[0]["headers"] == [
        (b"content-type", b"application/json"),
        (b"content-length", b"2"),
    ]


async def test_send_detail_writes_the_detail_with_a_space_after_the_colon():
    sent = await _sent(
        lambda send: send_detail(
            send, 401, "Authentication required", 'Bearer resource_metadata="m"'
        )
    )

    body = b'{"detail": "Authentication required"}'
    assert sent == [
        {
            "type": "http.response.start",
            "status": 401,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"www-authenticate", b'Bearer resource_metadata="m"'),
            ],
        },
        {"type": "http.response.body", "body": body},
    ]


async def test_a_stopped_mount_answers_503_with_the_compact_body():
    slot = MountSlot()

    sent = await _sent(lambda send: slot({"type": "http"}, None, send))

    body = b'{"detail":"MCP server is not running"}'
    assert sent == [
        {
            "type": "http.response.start",
            "status": 503,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        },
        {"type": "http.response.body", "body": body},
    ]
