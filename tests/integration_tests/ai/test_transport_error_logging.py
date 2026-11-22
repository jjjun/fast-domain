"""Server log lines for 4xx answers of the MCP transport (responses are unchanged)."""

from __future__ import annotations

import json
import logging

import pytest

# The ai feature requires the optional `ai` extra (mcp).
pytest.importorskip("mcp")

from fastapi import FastAPI

from fast_domain.ai.api import ai_lifespan, transport_log
from fast_domain.ai.config import McpExternalAuthConfig
from fast_domain.config import config
from fast_domain.testing import create_test_user_with_role, mock_external_idp

RESOURCE = "https://api.example.test/mcp"
LOGGER_NAME = "fast_domain.ai.api.auth_guard"
LINE_PREFIX = "MCP transport answered"

_INIT_BODY = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "1.0"},
    },
}
_INITIALIZED_BODY = {"jsonrpc": "2.0", "method": "notifications/initialized"}
_TOOLS_LIST_BODY = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
_ACCEPT = "application/json, text/event-stream"
_UNSUPPORTED_VERSION = {"MCP-Protocol-Version": "2099-01-01"}
# The SDK checks the request envelope and the routing headers before it looks at
# the version, so a request it answers "Unsupported protocol version" to must
# carry both.
_UNSUPPORTED_VERSION_ENVELOPE_BODY = {
    "jsonrpc": "2.0",
    "id": 2,
    "method": "tools/list",
    "params": {
        "_meta": {
            "io.modelcontextprotocol/protocolVersion": "2099-01-01",
            "io.modelcontextprotocol/clientCapabilities": {},
        }
    },
}
_UNSUPPORTED_VERSION_ENVELOPE_HEADERS = {
    **_UNSUPPORTED_VERSION,
    "Mcp-Method": "tools/list",
}


@pytest.fixture
def ai_enabled():
    original = config.ai.enable
    original_registration = config.auth.allow_user_registration
    config.ai.enable = True
    config.auth.allow_user_registration = True
    try:
        yield
    finally:
        config.ai.enable = original
        config.auth.allow_user_registration = original_registration


@pytest.fixture
def idp(monkeypatch):
    return mock_external_idp(monkeypatch, audience=RESOURCE)


@pytest.fixture
def external_auth(monkeypatch, idp):
    external_auth = McpExternalAuthConfig(
        issuer=idp.issuer,
        jwks_url=idp.jwks_url,
        resource=RESOURCE,
        allowed_subjects=[idp.subject],
    )
    monkeypatch.setattr(config.ai, "external_auth", external_auth)
    return external_auth


@pytest.fixture
def guard_log(caplog):
    """Capture the guard logger at INFO."""
    with caplog.at_level(logging.INFO, logger=LOGGER_NAME):
        yield caplog


def _build_app() -> FastAPI:
    from fast_domain.auth.api.routes import create_auth_router

    app = FastAPI(lifespan=ai_lifespan)
    app.include_router(create_auth_router())
    return app


def _post(client, token, *, body=None, content=None, headers=None):
    """POST to the mount without following redirects.

    ``body`` is sent as JSON; ``content`` as raw bytes with a JSON content type.
    """
    request_headers = {"Accept": _ACCEPT}
    if token is not None:
        request_headers["Authorization"] = f"Bearer {token}"
    if content is not None:
        request_headers["Content-Type"] = "application/json"
    request_headers.update(headers or {})
    kwargs = {"content": content} if content is not None else {"json": body}
    return client.post(
        "/mcp", headers=request_headers, follow_redirects=False, **kwargs
    )


def _messages(log) -> list[str]:
    return [record.getMessage() for record in log.records if record.name == LOGGER_NAME]


def _transport_lines(log) -> list[str]:
    return [message for message in _messages(log) if message.startswith(LINE_PREFIX)]


# --- one line per 4xx, with the reason --------------------------------------------


def test_an_unsupported_protocol_version_is_named(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        response = _post(
            client,
            idp.mint(),
            body=_UNSUPPORTED_VERSION_ENVELOPE_BODY,
            headers=_UNSUPPORTED_VERSION_ENVELOPE_HEADERS,
        )

    assert response.status_code == 400
    [line] = _transport_lines(guard_log)
    assert "answered 400 to 'tools/list'" in line
    assert "protocol_version='2099-01-01'" in line
    assert "Unsupported protocol version" in line
    assert f"accept='{_ACCEPT}'" in line
    assert "content_type='application/json'" in line
    assert line.endswith("session_id=absent")


def test_a_body_that_is_not_json_is_named(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        response = _post(client, idp.mint(), content=b"this is not json")

    assert response.status_code == 400
    [line] = _transport_lines(guard_log)
    assert "answered 400 to 'unparsed body'" in line
    assert "Parse error" in line


def test_a_message_that_fails_validation_is_logged_without_its_input_value(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": "marker-input"}
    client = auth_client_factory(_build_app())
    with client:
        response = _post(client, idp.mint(), body=body)

    assert response.status_code == 400
    assert "marker-input" in response.text  # the response itself is unchanged
    [line] = _transport_lines(guard_log)
    assert "answered 400 to 'tools/list'" in line
    assert "Validation error" in line
    # The 2.x SDK opens the message with a four-member union header, so the
    # 200-character cap on the logged detail cuts it before its first input
    # value. The redaction is therefore checked on the detail the line is made of.
    assert "JSONRPCRequest.params" in line
    assert "input_value=<redacted>" in transport_log.describe_detail(response.content)
    assert "marker-input" not in "\n".join(_messages(guard_log))


def test_an_accept_header_the_transport_refuses_is_named(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        response = _post(
            client, idp.mint(), body=_INIT_BODY, headers={"Accept": "text/plain"}
        )

    assert response.status_code == 406
    [line] = _transport_lines(guard_log)
    assert "answered 406 to " in line
    assert "accept='text/plain'" in line
    assert "Not Acceptable" in line


def test_a_content_type_the_security_check_refuses_is_named(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    # The SDK's transport security answers a plain-text 400 before its own 415 check.
    client = auth_client_factory(_build_app())
    with client:
        response = _post(
            client,
            idp.mint(),
            content=json.dumps(_INIT_BODY).encode(),
            headers={"Content-Type": "text/plain"},
        )

    assert response.status_code == 400
    [line] = _transport_lines(guard_log)
    assert "answered 400 to " in line
    assert "content_type='text/plain'" in line
    assert "Invalid Content-Type header" in line


def test_a_content_type_the_transport_refuses_is_named(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        response = _post(
            client,
            idp.mint(),
            content=json.dumps(_INIT_BODY).encode(),
            headers={"Content-Type": "application/json-patch+json"},
        )

    assert response.status_code == 415
    [line] = _transport_lines(guard_log)
    assert "answered 415 to " in line
    assert "content_type='application/json-patch+json'" in line
    assert "Unsupported Media Type" in line


def test_a_session_id_is_reported_as_present_and_its_value_is_not_logged(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        response = _post(
            client,
            idp.mint(),
            body=_TOOLS_LIST_BODY,
            headers={**_UNSUPPORTED_VERSION, "Mcp-Session-Id": "session-marker"},
        )

    assert response.status_code == 400
    [line] = _transport_lines(guard_log)
    assert line.endswith("session_id=present")
    assert "session-marker" not in "\n".join(_messages(guard_log))


# --- what is not logged ----------------------------------------------------------


def test_successful_requests_log_no_transport_line(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        initialize = _post(client, idp.mint(), body=_INIT_BODY)
        initialized = _post(client, idp.mint(), body=_INITIALIZED_BODY)
        tools = _post(client, idp.mint(), body=_TOOLS_LIST_BODY)

    assert initialize.status_code == 200
    assert initialized.status_code == 202
    assert tools.status_code == 200
    assert _transport_lines(guard_log) == []
    assert len(_messages(guard_log)) == 3  # the three unchanged acceptance lines


def test_the_guards_own_401_logs_no_transport_line(
    ai_enabled, auth_client_factory, external_auth, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        response = _post(client, None, body=_TOOLS_LIST_BODY, headers=_UNSUPPORTED_VERSION)

    assert response.status_code == 401
    assert _messages(guard_log) == []


def test_the_guards_own_403_logs_only_its_rejection_line(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        response = _post(
            client,
            idp.mint(sub="idp|someone-else"),
            body=_TOOLS_LIST_BODY,
            headers=_UNSUPPORTED_VERSION,
        )

    assert response.status_code == 403
    assert _transport_lines(guard_log) == []
    assert _messages(guard_log) == [
        "MCP external token rejected: subject_not_allowed (sub='idp|someone-else')"
    ]


def test_nothing_secret_is_logged(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    token = idp.mint()
    headers = {**_UNSUPPORTED_VERSION, "Cookie": "session=cookie-marker"}
    body = {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"k": "params-marker"}}
    bad_params = {**body, "params": "params-marker-text"}
    client = auth_client_factory(_build_app())
    with client:
        client.cookies.clear()
        responses = [
            _post(client, token, body=body, headers=headers),
            _post(client, token, body=bad_params, headers=headers),
        ]

    assert [response.status_code for response in responses] == [400, 400]
    assert len(_transport_lines(guard_log)) == 2
    for record in guard_log.records:
        rendered = record.getMessage() + repr(record.args)
        assert record.exc_info is None
        assert "cookie-marker" not in rendered
        assert "params-marker" not in rendered
        assert token not in rendered
        for part in token.split("."):
            assert part not in rendered
        assert "Bearer" not in rendered


def test_a_transport_line_is_logged_at_info(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        _post(client, idp.mint(), body=_TOOLS_LIST_BODY, headers=_UNSUPPORTED_VERSION)

    [record] = [r for r in guard_log.records if r.getMessage().startswith(LINE_PREFIX)]
    assert record.levelno == logging.INFO
    assert [r for r in guard_log.records if r.levelno >= logging.WARNING] == []


# --- both authorization paths ----------------------------------------------------


def test_a_fast_domain_admin_token_logs_the_same_line(
    ai_enabled, auth_client_factory, external_auth, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        admin_auth = create_test_user_with_role(
            client, email="mcp-transport-log@example.com", role="admin"
        )
        response = _post(
            client,
            admin_auth["access_token"],
            body=_TOOLS_LIST_BODY,
            headers=_UNSUPPORTED_VERSION,
        )

    assert response.status_code == 400
    [line] = _transport_lines(guard_log)
    assert "answered 400 to 'tools/list'" in line
    assert "protocol_version='2099-01-01'" in line


def test_an_external_token_logs_the_same_line(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        response = _post(
            client, idp.mint(), body=_TOOLS_LIST_BODY, headers=_UNSUPPORTED_VERSION
        )

    assert response.status_code == 400
    [line] = _transport_lines(guard_log)
    assert "answered 400 to 'tools/list'" in line
    assert "protocol_version='2099-01-01'" in line


def test_the_admin_path_logs_without_external_auth(
    ai_enabled, auth_client_factory, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        admin_auth = create_test_user_with_role(
            client, email="mcp-transport-log-plain@example.com", role="admin"
        )
        response = _post(
            client,
            admin_auth["access_token"],
            content=b"not json",
        )

    assert response.status_code == 400
    [line] = _transport_lines(guard_log)
    assert "answered 400 to 'unparsed body'" in line


# --- large bodies ----------------------------------------------------------------


def test_a_rejected_body_over_the_copy_limit_is_named_by_its_size(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        response = _post(client, idp.mint(), content=b"x" * 70000)

    assert response.status_code == 400
    [line] = _transport_lines(guard_log)
    assert "answered 400 to 'body over 65536 bytes'" in line
    assert "Parse error" in line


def test_a_valid_request_over_the_copy_limit_is_still_read_in_full(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    body = json.loads(json.dumps(_INIT_BODY))
    body["params"]["clientInfo"]["name"] = "n" * 70000
    client = auth_client_factory(_build_app())
    with client:
        response = _post(client, idp.mint(), body=body)

    assert response.status_code == 200
    assert response.json()["result"]["serverInfo"]["name"] == "fast-domain-ai"
    assert _transport_lines(guard_log) == []


# --- responses are unchanged -------------------------------------------------------


async def _pass_through(app, scope, receive, send, *, mount_name=None):
    await app(scope, receive, send)


def _refused_requests():
    """Requests the transport refuses: (name, body, content, headers)."""
    init = json.dumps(_INIT_BODY).encode()
    return [
        ("version", _TOOLS_LIST_BODY, None, _UNSUPPORTED_VERSION),
        ("parse", None, b"this is not json", {}),
        (
            "validation",
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": "x"},
            None,
            {},
        ),
        ("accept", _INIT_BODY, None, {"Accept": "text/plain"}),
        ("content-type-security", None, init, {"Content-Type": "text/plain"}),
        ("content-type", None, init, {"Content-Type": "application/json-patch+json"}),
    ]


def test_the_response_is_the_one_the_transport_returns_without_the_helper(
    ai_enabled, auth_client_factory, external_auth, idp, monkeypatch, guard_log
):
    def run(client):
        return [
            _post(client, idp.mint(), body=body, content=content, headers=headers)
            for _, body, content, headers in _refused_requests()
        ]

    client = auth_client_factory(_build_app())
    with client:
        observed = run(client)
        monkeypatch.setattr(transport_log, "call_with_transport_log", _pass_through)
        plain = run(client)

    assert len(_transport_lines(guard_log)) == len(_refused_requests())
    assert [r.status_code for r in observed] == [400, 400, 400, 406, 400, 415]
    for with_helper, without_helper in zip(observed, plain, strict=True):
        assert with_helper.status_code == without_helper.status_code
        assert dict(with_helper.headers) == dict(without_helper.headers)
        assert with_helper.content == without_helper.content
        assert with_helper.content
