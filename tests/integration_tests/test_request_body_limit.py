from __future__ import annotations

import pytest
from fastapi import APIRouter, Request

from tests.support.asgi import run_asgi_request


def _build_body_limited_app(monkeypatch, *, global_limit: int = 64):
    from fast_domain import create_app
    from fast_domain.config import config
    from fast_domain.request_body_limit import body_limited_route_class

    monkeypatch.setattr(config.files, "max_request_body_bytes", global_limit)
    limited_router = APIRouter(route_class=body_limited_route_class(8))

    @limited_router.post("/limited")
    async def limited(payload: dict):
        return payload

    normal_router = APIRouter()

    @normal_router.post("/normal")
    async def normal(request: Request):
        return {"length": len(await request.body())}

    return create_app(routers=[limited_router, normal_router])


def test_body_limited_route_rejects_chunked_body_after_bounded_read(monkeypatch):
    app = _build_body_limited_app(monkeypatch)
    body = b'{"value":"abcdef"}'

    status, response_body, received_bytes = run_asgi_request(
        app,
        path="/limited",
        body=body,
        headers=[
            (b"content-type", b"application/json"),
            (b"transfer-encoding", b"chunked"),
        ],
        chunk_size=4,
    )

    assert status == 413
    assert response_body == b"Request body too large"
    assert received_bytes <= 8 + 4
    assert received_bytes < len(body)


def test_body_limited_route_rejects_declared_body_without_reading(monkeypatch):
    app = _build_body_limited_app(monkeypatch)
    body = b'{"value":"abcdef"}'

    status, response_body, received_bytes = run_asgi_request(
        app,
        path="/limited",
        body=body,
        headers=[
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
        ],
        chunk_size=4,
    )

    assert status == 413
    assert response_body == b"Request body too large"
    assert received_bytes == 0


def test_body_limited_route_allows_body_at_or_below_limit(monkeypatch):
    app = _build_body_limited_app(monkeypatch)
    body = b'{"x":1}'

    status, response_body, received_bytes = run_asgi_request(
        app,
        path="/limited",
        body=body,
        headers=[
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
        ],
        chunk_size=4,
    )

    assert status == 200
    assert response_body == body
    assert received_bytes == len(body)


def test_body_limited_route_cannot_exceed_effective_global_limit(monkeypatch):
    from fast_domain.config import config
    from fast_domain.request_body_limit import body_limited_route_class

    monkeypatch.setattr(config.files, "max_request_body_bytes", 8)

    with pytest.raises(ValueError, match="must not exceed the effective global"):
        body_limited_route_class(9)


def test_global_body_limit_remains_active_for_other_routes(monkeypatch):
    app = _build_body_limited_app(monkeypatch)
    small_body = b"x" * 20
    status, response_body, received_bytes = run_asgi_request(
        app,
        path="/normal",
        body=small_body,
        headers=[(b"content-length", str(len(small_body)).encode("ascii"))],
        chunk_size=8,
    )

    assert status == 200
    assert response_body == b'{"length":20}'
    assert received_bytes == len(small_body)

    oversized_body = b"x" * 128
    status, response_body, received_bytes = run_asgi_request(
        app,
        path="/normal",
        body=oversized_body,
        headers=[(b"transfer-encoding", b"chunked")],
        chunk_size=16,
    )

    assert status == 413
    assert response_body == b"Request body too large"
    assert received_bytes <= 64 + 16
    assert received_bytes < len(oversized_body)
