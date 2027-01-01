from __future__ import annotations

import pytest
from fastapi import APIRouter, Form, Request, UploadFile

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


# --- Caps by content type ------------------------------------------------------------

JSON_CAP = 2 * 1024 * 1024
URLENCODED_CAP = 256 * 1024
ROUTE_CAP = 4 * 1024 * 1024
CHUNK = 64 * 1024

JSON_CONTENT_TYPES = [
    b"application/json",
    b"application/problem+json",
    b"Application/JSON; Charset=UTF-8",
    b"application/vnd.api+json;version=1",
    b"",
    None,
]
URLENCODED_CONTENT_TYPES = [
    b"application/x-www-form-urlencoded",
    b"application/x-www-form-urlencoded; charset=utf-8",
    b"Application/X-WWW-Form-Urlencoded",
]


def _json_body(size: int) -> bytes:
    prefix, suffix = b'{"value":"', b'"}'
    return prefix + b"x" * (size - len(prefix) - len(suffix)) + suffix


def _urlencoded_body(size: int) -> bytes:
    # One field may not exceed 1 MiB in Starlette; the caps used here are lower.
    return b"value=" + b"x" * (size - len(b"value="))


def _multipart_body(file_size: int, *, boundary: bytes) -> bytes:
    return b"\r\n".join(
        [
            b"--" + boundary,
            b'Content-Disposition: form-data; name="file"; filename="data.bin"',
            b"Content-Type: application/octet-stream",
            b"",
            b"x" * file_size,
            b"--" + boundary + b"--",
            b"",
        ]
    )


def _headers(
    content_type: bytes | None, body: bytes, *, declared: bool
) -> list[tuple[bytes, bytes]]:
    headers = [] if content_type is None else [(b"content-type", content_type)]
    if declared:
        headers.append((b"content-length", str(len(body)).encode("ascii")))
    else:
        headers.append((b"transfer-encoding", b"chunked"))
    return headers


def _send(app, path: str, body: bytes, content_type: bytes | None, *, declared: bool):
    return run_asgi_request(
        app,
        path=path,
        body=body,
        headers=_headers(content_type, body, declared=declared),
        chunk_size=CHUNK,
    )


def _plain_router() -> APIRouter:
    router = APIRouter()

    @router.post("/json")
    async def read_json(payload: dict):
        return {"length": len(payload["value"])}

    @router.post("/form")
    async def read_form(value: str = Form()):
        return {"length": len(value)}

    @router.post("/upload")
    async def read_upload(file: UploadFile):
        return {"length": file.size}

    @router.post("/raw")
    async def read_raw(request: Request):
        return {"length": len(await request.body())}

    @router.post("/unread")
    async def leave_unread():
        return {"read": False}

    return router


def _route_capped_router() -> APIRouter:
    from fast_domain.request_body_limit import body_limited_route_class

    router = APIRouter(route_class=body_limited_route_class(ROUTE_CAP))

    @router.post("/large")
    async def read_large(request: Request):
        return {"length": len(await request.body())}

    return router


@pytest.fixture
def content_type_caps_app():
    """An app from ``create_app()`` with the default caps."""
    from fast_domain import create_app

    return create_app(routers=[_plain_router(), _route_capped_router()])


@pytest.mark.parametrize("content_type", JSON_CONTENT_TYPES)
def test_json_over_its_cap_is_rejected(content_type_caps_app, content_type):
    body = _json_body(JSON_CAP + 1)
    status, response_body, received_bytes = _send(
        content_type_caps_app, "/json", body, content_type, declared=True
    )

    assert (status, response_body) == (413, b"Request body too large")
    assert received_bytes == 0

    body = _json_body(JSON_CAP + 4 * CHUNK)
    status, response_body, received_bytes = _send(
        content_type_caps_app, "/json", body, content_type, declared=False
    )

    assert (status, response_body) == (413, b"Request body too large")
    assert received_bytes == JSON_CAP + CHUNK


@pytest.mark.parametrize("declared", [True, False], ids=["declared", "chunked"])
def test_json_exactly_at_its_cap_is_accepted(content_type_caps_app, declared):
    body = _json_body(JSON_CAP)

    status, _, received_bytes = _send(
        content_type_caps_app, "/json", body, b"application/json", declared=declared
    )

    assert status == 200
    assert received_bytes == JSON_CAP


@pytest.mark.parametrize("content_type", URLENCODED_CONTENT_TYPES)
def test_urlencoded_over_its_cap_is_rejected(content_type_caps_app, content_type):
    body = _urlencoded_body(URLENCODED_CAP + 1)
    status, response_body, received_bytes = _send(
        content_type_caps_app, "/form", body, content_type, declared=True
    )

    assert (status, response_body) == (413, b"Request body too large")
    assert received_bytes == 0

    body = _urlencoded_body(URLENCODED_CAP + 4 * CHUNK)
    status, response_body, received_bytes = _send(
        content_type_caps_app, "/form", body, content_type, declared=False
    )

    assert (status, response_body) == (413, b"Request body too large")
    assert received_bytes == URLENCODED_CAP + CHUNK


@pytest.mark.parametrize("declared", [True, False], ids=["declared", "chunked"])
def test_urlencoded_exactly_at_its_cap_is_accepted(content_type_caps_app, declared):
    body = _urlencoded_body(URLENCODED_CAP)

    status, _, received_bytes = _send(
        content_type_caps_app,
        "/form",
        body,
        b"application/x-www-form-urlencoded",
        declared=declared,
    )

    assert status == 200
    assert received_bytes == URLENCODED_CAP


@pytest.mark.parametrize("declared", [True, False], ids=["declared", "chunked"])
def test_uploads_are_not_subject_to_the_content_type_caps(
    content_type_caps_app, declared
):
    size = JSON_CAP + CHUNK
    multipart = _multipart_body(size, boundary=b"upload-boundary")

    status, response_body, _ = _send(
        content_type_caps_app,
        "/upload",
        multipart,
        b"multipart/form-data; boundary=upload-boundary",
        declared=declared,
    )
    assert (status, response_body) == (200, b'{"length":%d}' % size)

    status, response_body, _ = _send(
        content_type_caps_app,
        "/raw",
        b"x" * size,
        b"application/octet-stream",
        declared=declared,
    )
    assert (status, response_body) == (200, b'{"length":%d}' % size)


@pytest.mark.parametrize("declared", [True, False], ids=["declared", "chunked"])
@pytest.mark.parametrize(
    "content_type", [b"application/json", b"application/x-www-form-urlencoded"]
)
def test_route_cap_replaces_the_content_type_caps(
    content_type_caps_app, content_type, declared
):
    accepted = b"x" * ROUTE_CAP
    status, response_body, _ = _send(
        content_type_caps_app, "/large", accepted, content_type, declared=declared
    )
    assert (status, response_body) == (200, b'{"length":%d}' % ROUTE_CAP)

    rejected = b"x" * (ROUTE_CAP + 2 * CHUNK)
    status, response_body, received_bytes = _send(
        content_type_caps_app, "/large", rejected, content_type, declared=declared
    )
    assert (status, response_body) == (413, b"Request body too large")
    assert received_bytes == (0 if declared else ROUTE_CAP + CHUNK)


def test_route_cap_also_replaces_the_caps_of_an_outer_app():
    """A route of a mounted app lifts the content-type caps of every app around it."""
    from fast_domain import create_app

    outer = create_app()
    outer.mount(
        "/inner", create_app(routers=[_plain_router(), _route_capped_router()])
    )
    body = _json_body(JSON_CAP + CHUNK)

    status, _, _ = _send(
        outer, "/inner/large", body, b"application/json", declared=True
    )
    assert status == 200

    status, _, received_bytes = _send(
        outer, "/inner/json", body, b"application/json", declared=True
    )
    assert status == 413
    assert received_bytes == 0


def test_a_route_that_does_not_read_its_body_still_answers(content_type_caps_app):
    """The content-type caps apply when the body is read, not on entry."""
    status, response_body, received_bytes = _send(
        content_type_caps_app,
        "/unread",
        _json_body(JSON_CAP + 1),
        b"application/json",
        declared=True,
    )

    assert (status, response_body) == (200, b'{"read":false}')
    assert received_bytes == 0


@pytest.mark.parametrize("declared", [True, False], ids=["declared", "chunked"])
def test_overall_cap_wins_over_a_route_cap_and_the_content_type_caps(declared):
    from fastapi import FastAPI

    from fast_domain.request_body_limit import RequestBodyLimitMiddleware

    app = FastAPI()
    app.include_router(_plain_router())
    app.include_router(_route_capped_router())
    app = RequestBodyLimitMiddleware(
        app,
        max_body_bytes=CHUNK,
        max_json_body_bytes=4 * CHUNK,
        max_urlencoded_body_bytes=4 * CHUNK,
    )
    body = _json_body(3 * CHUNK)

    for path in ("/large", "/json"):
        status, response_body, received_bytes = _send(
            app, path, body, b"application/json", declared=declared
        )
        assert (status, response_body) == (413, b"Request body too large")
        assert received_bytes == (0 if declared else 2 * CHUNK)


def test_content_type_caps_can_be_turned_off(monkeypatch):
    from fast_domain import create_app
    from fast_domain.config import config

    monkeypatch.setattr(config.files, "max_json_body_bytes", 0)
    monkeypatch.setattr(config.files, "max_urlencoded_body_bytes", 0)
    monkeypatch.setattr(config.files, "max_request_body_bytes", JSON_CAP + 2 * CHUNK)
    app = create_app(routers=[_plain_router()])

    for content_type in (b"application/json", b"application/x-www-form-urlencoded"):
        status, _, _ = _send(
            app, "/raw", b"x" * (JSON_CAP + CHUNK), content_type, declared=False
        )
        assert status == 200

        status, _, _ = _send(
            app, "/raw", b"x" * (JSON_CAP + 4 * CHUNK), content_type, declared=False
        )
        assert status == 413


def test_content_type_caps_apply_without_an_overall_cap(monkeypatch):
    from fast_domain import create_app
    from fast_domain.config import config

    monkeypatch.setattr(config.files, "max_request_body_bytes", 0)
    app = create_app(routers=[_plain_router()])

    status, _, _ = _send(
        app, "/json", _json_body(JSON_CAP + 1), b"application/json", declared=True
    )
    assert status == 413


@pytest.mark.parametrize("name", ["max_json_body_bytes", "max_urlencoded_body_bytes"])
def test_create_app_rejects_a_negative_content_type_cap(monkeypatch, name):
    from fast_domain import create_app
    from fast_domain.config import config

    monkeypatch.setattr(config.files, name, -1)

    with pytest.raises(ValueError, match=f"{name} must not be negative"):
        create_app()


def test_middleware_has_no_content_type_caps_by_default():
    from fastapi import FastAPI

    from fast_domain.request_body_limit import RequestBodyLimitMiddleware

    app = FastAPI()
    app.include_router(_plain_router())
    app = RequestBodyLimitMiddleware(app, max_body_bytes=ROUTE_CAP)

    status, _, _ = _send(
        app, "/json", _json_body(JSON_CAP + CHUNK), b"application/json", declared=True
    )
    assert status == 200


@pytest.mark.parametrize(
    "name", ["max_body_bytes", "max_json_body_bytes", "max_urlencoded_body_bytes"]
)
def test_middleware_rejects_a_cap_that_is_not_positive(name):
    from fast_domain.request_body_limit import RequestBodyLimitMiddleware

    with pytest.raises(ValueError, match=f"{name} must be greater than zero"):
        RequestBodyLimitMiddleware(None, **{"max_body_bytes": 1, name: 0})


@pytest.mark.parametrize(
    "content_types",
    [
        [b"application/json"],
        [b"APPLICATION/JSON"],
        [b"application/json;charset=utf-8"],
        [b' application/json ; x="a;b"'],
        [b"application/problem+json"],
        [b"application/+json"],
        [b"application/json+json; a"],
        [b'application/json";"'],
        [b"application/json, text/plain"],
        [b"application/jsonp"],
        [b"application/json/x"],
        [b"text/json"],
        [b"text/plain"],
        [b"json"],
        [b";application/json"],
        [b" "],
        [b""],
        [],
        [b"application/json", b"text/plain"],
        [b"text/plain", b"application/json"],
        [b"application/json\xa0"],
        [b"application/x-www-form-urlencoded"],
        [b"Application/X-WWW-Form-Urlencoded"],
        [b" application/x-www-form-urlencoded ; charset=utf-8"],
        [b"Application/X-WWW-Form-Urlencoded; charset=utf-8"],
        [b'application/x-www-form-urlencoded; a="b;c"'],
        [b'application/x-www-form-urlencoded";"'],
        [b"application/x-www-form-urlencoded, text/plain"],
        [b"application/x-www-form-urlencoded\xa0"],
        [b"application/x-www-form-urlencoded", b"text/plain"],
        [b"text/plain", b"application/x-www-form-urlencoded"],
        [b"multipart/form-data"],
    ],
    ids=repr,
)
def test_every_body_the_parsers_accept_is_capped(content_types):
    """A content type FastAPI or Starlette parses is never outside the caps.

    The uncapped app shows what the installed parsers accept, so the test also
    fails when an upgrade makes them accept more than the caps recognize.
    """
    from fastapi import FastAPI

    from fast_domain.request_body_limit import RequestBodyLimitMiddleware

    app = FastAPI(strict_content_type=False)
    app.include_router(_plain_router())
    capped_app = RequestBodyLimitMiddleware(
        app, max_body_bytes=1024, max_json_body_bytes=8, max_urlencoded_body_bytes=8
    )
    headers = [(b"content-type", value) for value in content_types]

    def status_of(asgi_app, path, body):
        return run_asgi_request(
            asgi_app, path=path, body=body, headers=headers, chunk_size=1024
        )[0]

    for path, body in (("/json", _json_body(32)), ("/form", _urlencoded_body(32))):
        if status_of(app, path, body) == 200:
            assert status_of(capped_app, path, body) == 413

    # The caps stay off for a content type that neither parser knows.
    main_type = content_types[0].strip().lower() if content_types else b""
    if main_type in {b"text/plain", b"application/jsonp", b"multipart/form-data"}:
        assert status_of(capped_app, "/raw", b"x" * 32) == 200
