"""Helpers that call an ASGI app directly, without a test client."""

from __future__ import annotations

import asyncio


def run_asgi_request(
    app,
    *,
    path: str,
    body: bytes,
    headers: list[tuple[bytes, bytes]],
    chunk_size: int,
    method: str = "POST",
) -> tuple[int, bytes, int]:
    """Send one request to ``app`` and count the body bytes it reads.

    ``receive`` hands out ``body`` in pieces of ``chunk_size`` bytes, one piece
    per call, and answers ``http.disconnect`` after the last piece. Returns the
    response status, the response body, and the number of body bytes handed to
    the app, so a test can check how much of the body the app read before it
    answered.

    The request runs in its own event loop (``asyncio.run``): call this from a
    synchronous test.
    """
    messages = []
    chunks = [
        body[index : index + chunk_size]
        for index in range(0, len(body), chunk_size)
    ]
    receive_index = 0
    received_bytes = 0

    async def receive():
        nonlocal receive_index, received_bytes
        if receive_index == len(chunks):
            return {"type": "http.disconnect"}
        chunk = chunks[receive_index]
        receive_index += 1
        received_bytes += len(chunk)
        return {
            "type": "http.request",
            "body": chunk,
            "more_body": receive_index < len(chunks),
        }

    async def send(message):
        messages.append(message)

    async def invoke():
        await app(
            {
                "type": "http",
                "asgi": {"version": "3.0", "spec_version": "2.3"},
                "http_version": "1.1",
                "method": method,
                "scheme": "http",
                "path": path,
                "raw_path": path.encode("ascii"),
                "query_string": b"",
                "root_path": "",
                "headers": headers,
                "client": ("testclient", 123),
                "server": ("testserver", 80),
                "state": {},
            },
            receive,
            send,
        )

    asyncio.run(invoke())
    status = next(
        message["status"]
        for message in messages
        if message["type"] == "http.response.start"
    )
    response_body = b"".join(
        message.get("body", b"")
        for message in messages
        if message["type"] == "http.response.body"
    )
    return status, response_body, received_bytes
