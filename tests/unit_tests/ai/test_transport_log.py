"""The MCP transport 4xx log helper on its own (fake ASGI app, no mount)."""

from __future__ import annotations

import json
import logging

import pytest

# Importing fast_domain.ai.api.* initializes the package that imports the MCP SDK.
pytest.importorskip("mcp")

from fast_domain.ai.api import transport_log
from fast_domain.ai.api.transport_log import (
    MAX_REQUEST_BODY_BYTES,
    call_with_transport_log,
    describe_detail,
    describe_request,
    redact_input_values,
)

LOGGER_NAME = "fast_domain.ai.api.auth_guard"

PYDANTIC_ONE = (
    "Validation error: 1 validation error for JSONRPCMessage\n"
    "  Input should be a valid dictionary [type=dict_type, "
    "input_value='marker-one', input_type=str]\n"
    "    For further information visit https://errors.pydantic.dev/2/v/dict_type"
)
PYDANTIC_SEVERAL = (
    "Validation error: 2 validation errors for JSONRPCMessage\n"
    "JSONRPCRequest.params\n"
    "  Input should be a valid dictionary [type=dict_type, "
    "input_value=['a', ['marker-two']], input_type=list]\n"
    "    For further information visit https://errors.pydantic.dev/2/v/dict_type\n"
    "JSONRPCNotification.params\n"
    "  Input should be a valid dictionary [type=dict_type, "
    "input_value={'k': 'marker-three'}, input_type=dict]\n"
    "    For further information visit https://errors.pydantic.dev/2/v/dict_type"
)


def _scope(headers=()):
    return {"type": "http", "method": "POST", "path": "/mcp", "headers": list(headers)}


def _json_rpc_error(message: str, code: int = -32600) -> bytes:
    return json.dumps(
        {"jsonrpc": "2.0", "id": "server-error", "error": {"code": code, "message": message}}
    ).encode()


class Recorder:
    """Stands in for the server: feeds request messages and records what is sent."""

    def __init__(self, request_messages=()):
        self._request_messages = list(request_messages)
        self.receive_calls = 0
        self.sent = []

    async def receive(self):
        self.receive_calls += 1
        return self._request_messages.pop(0)

    async def send(self, message):
        self.sent.append(message)


def _request(body: bytes, more_body: bool = False):
    return {"type": "http.request", "body": body, "more_body": more_body}


def _start(status: int):
    return {"type": "http.response.start", "status": status, "headers": []}


def _body(body: bytes, more_body: bool = False):
    return {"type": "http.response.body", "body": body, "more_body": more_body}


def _app_that(*, reads: int = 0, sends=()):
    """A fake ASGI app that reads ``reads`` request messages, then sends ``sends``."""
    read = []

    async def app(scope, receive, send):
        for _ in range(reads):
            read.append(await receive())
        for message in sends:
            await send(message)

    app.read = read
    return app


@pytest.fixture
def guard_log(caplog):
    with caplog.at_level(logging.INFO, logger=LOGGER_NAME):
        yield caplog


def _lines(log) -> list[str]:
    return [record.getMessage() for record in log.records if record.name == LOGGER_NAME]


# --- messages are passed on untouched -------------------------------------------


async def test_messages_are_passed_on_unchanged_and_in_order(guard_log):
    requests = [_request(b"{", more_body=True), _request(b'"a": 1}')]
    responses = [_start(400), _body(b"abc", True), _body(b"def", True), _body(b"ghi")]
    recorder = Recorder(requests)
    app = _app_that(reads=2, sends=responses)

    await call_with_transport_log(app, _scope(), recorder.receive, recorder.send)

    assert len(app.read) == 2
    assert all(got is sent for got, sent in zip(app.read, requests, strict=True))
    assert len(recorder.sent) == 4
    assert all(got is sent for got, sent in zip(recorder.sent, responses, strict=True))


async def test_the_app_gets_exactly_what_receive_returns_and_nothing_is_read_early(
    guard_log,
):
    recorder = Recorder([_request(b"x"), {"type": "http.disconnect"}])
    app = _app_that(reads=0, sends=[_start(400), _body(b"{}")])

    await call_with_transport_log(app, _scope(), recorder.receive, recorder.send)

    # The app never read, so the helper never read either.
    assert recorder.receive_calls == 0
    assert len(_lines(guard_log)) == 1


async def test_the_app_can_read_less_than_the_whole_body(guard_log):
    recorder = Recorder([_request(b"first", True), _request(b"second")])
    app = _app_that(reads=1, sends=[_start(415), _body(b"{}")])

    await call_with_transport_log(app, _scope(), recorder.receive, recorder.send)

    assert recorder.receive_calls == 1
    assert app.read == [_request(b"first", True)]


async def test_a_disconnect_message_is_passed_on(guard_log):
    disconnect = {"type": "http.disconnect"}
    recorder = Recorder([disconnect])
    app = _app_that(reads=1)

    await call_with_transport_log(app, _scope(), recorder.receive, recorder.send)

    assert app.read == [disconnect]
    assert app.read[0] is disconnect


# --- what is logged and when ----------------------------------------------------


@pytest.mark.parametrize("status", [200, 202, 301, 399, 500, 503])
async def test_only_a_4xx_is_logged(guard_log, status):
    recorder = Recorder([_request(b'{"method": "tools/list"}')])
    app = _app_that(reads=1, sends=[_start(status), _body(b"{}")])

    await call_with_transport_log(app, _scope(), recorder.receive, recorder.send)

    assert _lines(guard_log) == []


@pytest.mark.parametrize("status", [400, 404, 499])
async def test_every_4xx_is_logged(guard_log, status):
    recorder = Recorder([_request(b'{"method": "tools/list"}')])
    app = _app_that(reads=1, sends=[_start(status), _body(_json_rpc_error("nope"))])

    await call_with_transport_log(app, _scope(), recorder.receive, recorder.send)

    [line] = _lines(guard_log)
    assert line.startswith(f"MCP transport answered {status} to 'tools/list': 'nope'; ")


async def test_a_4xx_sent_in_several_chunks_is_logged_once_after_the_last_one(
    guard_log,
):
    payload = _json_rpc_error("split across chunks")
    chunks = [payload[:10], payload[10:30], payload[30:]]
    logged_before_send = []

    async def send(message):
        logged_before_send.append(len(_lines(guard_log)))

    async def app(scope, receive, send):
        await send(_start(400))
        await send(_body(chunks[0], True))
        await send(_body(chunks[1], True))
        await send(_body(chunks[2]))

    async def receive():
        return _request(b"")

    await call_with_transport_log(app, _scope(), receive, send)

    # Nothing is logged while a chunk is being sent; the line comes after the last.
    assert logged_before_send == [0, 0, 0, 0]
    [line] = _lines(guard_log)
    assert "'split across chunks'" in line


async def test_the_line_has_the_headers_and_only_the_presence_of_a_session_id(
    guard_log,
):
    scope = _scope(
        [
            (b"mcp-protocol-version", b"2099-01-01"),
            (b"accept", b"text/plain"),
            (b"content-type", b"application/json"),
            (b"mcp-session-id", b"session-marker"),
            (b"authorization", b"Bearer token-marker"),
            (b"cookie", b"a=cookie-marker"),
        ]
    )
    recorder = Recorder([_request(b'{"method": "tools/list"}')])
    app = _app_that(reads=1, sends=[_start(400), _body(_json_rpc_error("bad"))])

    await call_with_transport_log(app, scope, recorder.receive, recorder.send)

    assert _lines(guard_log) == [
        "MCP transport answered 400 to 'tools/list': 'bad'; "
        "protocol_version='2099-01-01', accept='text/plain', "
        "content_type='application/json', session_id=present"
    ]


async def test_absent_headers_are_logged_as_none(guard_log):
    recorder = Recorder([_request(b"")])
    app = _app_that(reads=1, sends=[_start(406), _body(_json_rpc_error("bad"))])

    await call_with_transport_log(app, _scope(), recorder.receive, recorder.send)

    [line] = _lines(guard_log)
    assert line.endswith(
        "protocol_version=None, accept=None, content_type=None, session_id=absent"
    )


async def test_the_request_params_and_id_are_never_logged(guard_log):
    body = json.dumps(
        {"jsonrpc": "2.0", "id": "id-marker", "method": "tools/call", "params": "params-marker"}
    ).encode()
    recorder = Recorder([_request(body)])
    app = _app_that(reads=1, sends=[_start(400), _body(_json_rpc_error("bad"))])

    await call_with_transport_log(app, _scope(), recorder.receive, recorder.send)

    [line] = _lines(guard_log)
    assert "'tools/call'" in line
    assert "id-marker" not in line
    assert "params-marker" not in line


async def test_the_logged_message_is_one_info_line(guard_log):
    recorder = Recorder([_request(b"line1\nline2")])
    app = _app_that(reads=1, sends=[_start(400), _body(_json_rpc_error("a\nb\rc"))])

    await call_with_transport_log(app, _scope(), recorder.receive, recorder.send)

    [record] = [r for r in guard_log.records if r.name == LOGGER_NAME]
    assert record.levelno == logging.INFO
    assert "\n" not in record.getMessage()
    assert "\r" not in record.getMessage()


# --- the copy limits -------------------------------------------------------------


async def test_a_body_of_exactly_the_limit_is_not_over(guard_log):
    padding = b" " * (MAX_REQUEST_BODY_BYTES - len(b'{"method": "x"}'))
    body = b'{"method": "x"}' + padding
    assert len(body) == MAX_REQUEST_BODY_BYTES
    recorder = Recorder([_request(body)])
    app = _app_that(reads=1, sends=[_start(400), _body(_json_rpc_error("bad"))])

    await call_with_transport_log(app, _scope(), recorder.receive, recorder.send)

    assert " to 'x': " in _lines(guard_log)[0]


async def test_a_body_over_the_limit_is_named_and_still_read_in_full(guard_log):
    chunks = [_request(b"a" * 40000, True), _request(b"b" * 40000)]
    recorder = Recorder(chunks)
    app = _app_that(reads=2, sends=[_start(400), _body(_json_rpc_error("bad"))])

    await call_with_transport_log(app, _scope(), recorder.receive, recorder.send)

    assert [len(m["body"]) for m in app.read] == [40000, 40000]
    [line] = _lines(guard_log)
    assert "to 'body over 65536 bytes': " in line


async def test_a_long_response_body_is_copied_up_to_the_limit_and_passed_on_in_full(
    guard_log,
):
    long_text = b"x" * 10000
    recorder = Recorder([_request(b"")])
    response = [_start(400), _body(long_text)]
    app = _app_that(reads=1, sends=response)

    await call_with_transport_log(app, _scope(), recorder.receive, recorder.send)

    assert recorder.sent[1] is response[1]
    assert len(recorder.sent[1]["body"]) == 10000
    [line] = _lines(guard_log)
    assert len(line) < 600


# --- logging can never break the response ---------------------------------------


async def test_a_logging_failure_does_not_reach_the_app(guard_log, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(transport_log, "describe_detail", broken)
    recorder = Recorder([_request(b"")])
    app = _app_that(reads=1, sends=[_start(400), _body(b"{}")])

    await call_with_transport_log(app, _scope(), recorder.receive, recorder.send)

    assert len(recorder.sent) == 2
    assert _lines(guard_log) == []


# --- the <rpc> label -------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (b'{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}', "tools/list"),
        (b'{"method": "notifications/initialized"}', "notifications/initialized"),
        (b'{"jsonrpc": "2.0", "id": 1, "result": {}}', "response"),
        (b'{"jsonrpc": "2.0", "id": 1, "error": {"code": 1}}', "response"),
        (b'{"jsonrpc": "2.0", "id": 1}', "unknown message"),
        (b'{"method": 5, "id": 1}', "unknown message"),
        (b"{}", "unknown message"),
        (b'"text"', "unknown message"),
        (b"42", "unknown message"),
        (b"null", "unknown message"),
        (b"[]", "batch of 0"),
        (b'[{"method": "a"}, {"method": "b"}, 3]', "batch of 3"),
        (b"", "unparsed body"),
        (b"not json", "unparsed body"),
        (b'{"method": "a"', "unparsed body"),
        (b"\xff\xfe\xfa", "unparsed body"),
        # Nested deeper than the JSON parser's recursion limit.
        pytest.param(b"[" * 100000 + b"]" * 100000, "unparsed body", id="too-deep"),
    ],
)
def test_describe_request_labels_the_message(body, expected):
    assert describe_request(body, over_limit=False) == expected


def test_describe_request_names_a_body_over_the_limit_without_parsing_it():
    assert (
        describe_request(b'{"method": "tools/list"}', over_limit=True)
        == "body over 65536 bytes"
    )


def test_describe_request_never_returns_params_or_the_id():
    label = describe_request(
        b'{"id": "id-marker", "method": "m", "params": {"k": "params-marker"}}', False
    )

    assert label == "m"


# --- the <detail> ----------------------------------------------------------------


def test_the_detail_is_the_message_of_a_json_rpc_error():
    assert describe_detail(_json_rpc_error("Parse error: boom")) == "Parse error: boom"


def test_the_detail_falls_back_to_the_detail_of_a_json_object():
    assert describe_detail(b'{"detail": "MCP server is not running"}') == (
        "MCP server is not running"
    )


@pytest.mark.parametrize(
    "body",
    [
        b'{"error": {"code": 1}}',
        b'{"error": "text", "detail": 5}',
        b'{"detail": ["a"]}',
        b"[1, 2]",
    ],
)
def test_the_detail_falls_back_to_the_text_of_any_other_json(body):
    assert describe_detail(body) == body.decode()


def test_the_detail_falls_back_to_the_plain_text_of_the_body():
    assert describe_detail(b"Bad Gateway") == "Bad Gateway"


def test_the_plain_text_detail_is_cut_to_200_bytes():
    assert describe_detail(b"y" * 1000) == "y" * 200


def test_the_plain_text_detail_replaces_bytes_that_are_not_utf8():
    assert describe_detail(b"ab\xff\xfecd") == "ab\N{REPLACEMENT CHARACTER}\N{REPLACEMENT CHARACTER}cd"


def test_a_truncated_json_body_is_read_as_text_without_the_input_value():
    body = (
        b'{"error": {"message": "Validation error [type=dict_type, '
        b"input_value='marker-one', input_type=str"
    )

    detail = describe_detail(body)

    assert "marker-one" not in detail
    assert detail.endswith("input_value=<redacted>")


def test_the_detail_of_a_validation_error_has_no_input_value():
    detail = describe_detail(_json_rpc_error(PYDANTIC_ONE))

    assert "marker-one" not in detail
    assert "input_value=<redacted>, input_type=str]" in detail


# --- redaction -------------------------------------------------------------------


def test_redaction_of_one_validation_error():
    assert redact_input_values(PYDANTIC_ONE) == (
        "Validation error: 1 validation error for JSONRPCMessage\n"
        "  Input should be a valid dictionary [type=dict_type, "
        "input_value=<redacted>, input_type=str]\n"
        "    For further information visit https://errors.pydantic.dev/2/v/dict_type"
    )


def test_redaction_of_several_validation_errors():
    redacted = redact_input_values(PYDANTIC_SEVERAL)

    assert "marker-two" not in redacted
    assert "marker-three" not in redacted
    assert redacted.count("input_value=<redacted>") == 2
    assert "input_type=list]" in redacted
    assert "input_type=dict]" in redacted
    assert "JSONRPCRequest.params" in redacted


def test_redaction_covers_a_value_that_contains_the_closing_marks():
    text = (
        "Input should be a valid dictionary [type=dict_type, "
        "input_value='a, input_type=x] marker', input_type=str]"
    )

    redacted = redact_input_values(text)

    assert "marker" not in redacted
    assert redacted.endswith("input_value=<redacted>, input_type=str]")


def test_redaction_covers_the_rest_of_a_cut_line():
    assert redact_input_values("[type=dict_type, input_value='cut mar") == (
        "[type=dict_type, input_value=<redacted>"
    )


def test_redaction_leaves_other_text_alone():
    text = "Bad Request: Unsupported protocol version: 2099-01-01. Supported versions: a"

    assert redact_input_values(text) == text
