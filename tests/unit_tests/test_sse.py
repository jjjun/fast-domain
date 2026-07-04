import inspect
from collections.abc import AsyncIterator
from typing import get_type_hints

from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.responses import Response

from fast_domain.sse import SSEConfig, SSEEvent, format_sse_event, sse_response


def test_format_sse_event_includes_standard_fields():
    event = SSEEvent(
        event="updated",
        data="payload",
        id="42",
        retry=5000,
    )

    assert format_sse_event(event) == (
        "event: updated\n"
        "data: payload\n"
        "id: 42\n"
        "retry: 5000\n\n"
    )


def test_format_sse_event_formats_multiline_data():
    event = SSEEvent(data="first\nsecond\r\nthird", event="message")

    assert format_sse_event(event) == (
        "event: message\n"
        "data: first\n"
        "data: second\n"
        "data: third\n\n"
    )


def test_sse_event_json_emits_compact_json_data():
    event = SSEEvent.json({"status": "ok", "count": 2}, event="updated", id="7")

    assert format_sse_event(event) == (
        "event: updated\n"
        'data: {"status":"ok","count":2}\n'
        "id: 7\n\n"
    )


def test_sse_event_json_preserves_non_ascii():
    event = SSEEvent.json({"name": "テスト"})

    assert format_sse_event(event) == 'data: {"name":"テスト"}\n\n'


def test_sse_event_json_leaves_string_data_untouched():
    event = SSEEvent(data="plain", event="message")

    assert format_sse_event(event) == "event: message\ndata: plain\n\n"


def test_format_sse_event_rejects_multiline_id():
    event = SSEEvent(data="payload", id="one\ntwo")

    try:
        format_sse_event(event)
    except ValueError as exc:
        assert str(exc) == "SSE id field must be a single line"
    else:
        raise AssertionError("Expected ValueError for multiline SSE id")


def test_sse_response_signature_hides_concrete_event_source_response():
    signature = inspect.signature(sse_response)
    hints = get_type_hints(sse_response)

    assert signature.return_annotation is Response
    assert hints["return"] is Response


def test_sse_response_sets_headers_and_streams_events():
    app = FastAPI()

    @app.get("/events")
    async def events_route():
        async def events() -> AsyncIterator[SSEEvent]:
            yield SSEEvent(event="ready", data="one", id="1")
            yield SSEEvent(data="two", retry=1000)

        return sse_response(events())

    response = TestClient(app).get("/events")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["connection"] == "keep-alive"
    assert response.headers["x-accel-buffering"] == "no"
    assert response.text == (
        "event: ready\n"
        "data: one\n"
        "id: 1\n"
        "retry: 3000\n\n"
        "data: two\n"
        "retry: 1000\n\n"
    )


def test_sse_config_extra_headers_override_defaults():
    config = SSEConfig(
        extra_headers={
            "Cache-Control": "no-store",
            "X-Custom-Header": "enabled",
        },
    )

    assert config.response_headers()["Cache-Control"] == "no-store"
    assert config.response_headers()["X-Custom-Header"] == "enabled"
