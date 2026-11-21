"""Server log lines for rejected MCP bearer tokens (responses are unchanged)."""

from __future__ import annotations

import logging

import pytest

# The ai feature requires the optional `ai` extra (mcp).
pytest.importorskip("mcp")

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI

from fast_domain.ai.api import ai_lifespan
from fast_domain.ai.config import McpExternalAuthConfig
from fast_domain.config import config
from fast_domain.testing import mock_external_idp

RESOURCE = "https://api.example.test/mcp"
LOGGER_NAME = "fast_domain.ai.api.auth_guard"
LONG_EXPIRED = 1_000_000_000
FAR_FUTURE = 4_102_444_800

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
_MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


@pytest.fixture
def ai_enabled():
    original = config.ai.enable
    config.ai.enable = True
    try:
        yield
    finally:
        config.ai.enable = original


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


def _post_mcp(client, token=None):
    headers = dict(_MCP_HEADERS)
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    return client.post("/mcp", json=_INIT_BODY, headers=headers)


def _messages(log) -> list[str]:
    return [record.getMessage() for record in log.records if record.name == LOGGER_NAME]


def _rejected(log) -> list[str]:
    return [message for message in _messages(log) if "rejected" in message]


# --- one line per detail ------------------------------------------------------


def _other_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


# Details reachable through the guard. ``malformed`` and ``other`` cannot occur
# there: the unverified issuer already parsed the token and matched.
HTTP_DETAIL_CASES = [
    pytest.param("algorithm", lambda idp: idp.mint(algorithm="RS384"), id="algorithm"),
    pytest.param("kid", lambda idp: idp.mint(headers={"kid": None}), id="kid"),
    pytest.param(
        "unknown_kid",
        lambda idp: idp.mint(headers={"kid": "unknown-kid"}),
        id="unknown_kid",
    ),
    pytest.param("signature", lambda idp: idp.mint(key=_other_key()), id="signature"),
    pytest.param("expired", lambda idp: idp.mint(exp=LONG_EXPIRED), id="expired"),
    pytest.param(
        "not_yet_valid", lambda idp: idp.mint(nbf=FAR_FUTURE), id="not_yet_valid"
    ),
    pytest.param(
        "audience",
        lambda idp: idp.mint(aud="https://api.example.test/other"),
        id="audience",
    ),
    pytest.param("missing_claim", lambda idp: idp.mint(sub=None), id="missing_claim"),
    pytest.param("subject", lambda idp: idp.mint(sub=""), id="subject"),
]


@pytest.mark.parametrize(("detail", "build"), HTTP_DETAIL_CASES)
def test_each_invalid_token_logs_its_detail_and_answers_as_before(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log, detail, build
):
    token = build(idp)
    client = auth_client_factory(_build_app())
    with client:
        response = _post_mcp(client, token)

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid access token"}
    assert response.headers["www-authenticate"] == (
        'Bearer error="invalid_token", '
        "resource_metadata=\"https://api.example.test/.well-known/"
        'oauth-protected-resource/mcp"'
    )
    rejected = _rejected(guard_log)
    assert len(rejected) == 1
    assert rejected[0].startswith(
        f"MCP external token rejected: invalid_token ({detail})"
    )


# --- audience and subject -----------------------------------------------------


def test_audience_rejection_logs_the_token_audience_and_the_resource(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        _post_mcp(client, idp.mint(aud="https://api.example.test/other"))

    assert _rejected(guard_log) == [
        "MCP external token rejected: invalid_token (audience): "
        "token aud='https://api.example.test/other', "
        "configured resource='https://api.example.test/mcp'"
    ]


def test_forged_token_logs_signature_and_no_audience(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    forged = idp.mint(key=_other_key(), aud="https://forged.example.test/odd")
    client = auth_client_factory(_build_app())
    with client:
        _post_mcp(client, forged)

    assert _rejected(guard_log) == [
        "MCP external token rejected: invalid_token (signature)"
    ]
    assert "forged.example.test" not in "\n".join(_messages(guard_log))


def test_subject_not_allowed_logs_the_subject(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        response = _post_mcp(client, idp.mint(sub="idp|someone-else"))

    assert response.status_code == 403
    assert response.json() == {"detail": "Subject is not allowed"}
    assert "www-authenticate" not in response.headers
    assert _rejected(guard_log) == [
        "MCP external token rejected: subject_not_allowed (sub='idp|someone-else')"
    ]


def test_forged_token_does_not_log_its_subject(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        _post_mcp(client, idp.mint(key=_other_key(), sub="idp|forged-subject"))

    assert "forged-subject" not in "\n".join(_messages(guard_log))


def test_long_audience_is_truncated(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        _post_mcp(client, idp.mint(aud="a" * 500))

    [message] = _rejected(guard_log)
    logged = message.split("token aud=", 1)[1].split(", configured resource=", 1)[0]
    assert len(logged) <= 200
    assert logged.endswith("...")
    assert "a" * 201 not in message


def test_long_subject_is_truncated(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        _post_mcp(client, idp.mint(sub="s" * 500))

    [message] = _rejected(guard_log)
    logged = message.split("(sub=", 1)[1]
    assert len(logged) <= 201  # at most 200 characters plus the closing ")"
    assert "s" * 201 not in message


def test_a_newline_in_a_logged_value_is_escaped(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        _post_mcp(client, idp.mint(aud="line1\nline2\rline3"))
        _post_mcp(client, idp.mint(sub="idp|a\nb"))

    messages = _rejected(guard_log)
    assert len(messages) == 2
    for message in messages:
        assert "\n" not in message
        assert "\r" not in message
    assert "line1\\nline2\\rline3" in messages[0]
    assert "idp|a\\nb" in messages[1]


# --- bearer values that never reach the external path ----------------------------


def test_a_value_that_is_not_a_jwt_logs_one_hint(
    ai_enabled, auth_client_factory, external_auth, guard_log
):
    opaque = "opaque-access-token-value-0123456789"
    client = auth_client_factory(_build_app())
    with client:
        response = _post_mcp(client, opaque)

    assert response.status_code == 401
    hints = [m for m in _messages(guard_log) if "not a JWT" in m]
    assert len(hints) == 1
    assert "opaque or encrypted access token" in hints[0]
    assert "audience" in hints[0]
    assert opaque not in "\n".join(_messages(guard_log))


def test_a_token_with_another_issuer_logs_one_hint_without_the_issuer(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        response = _post_mcp(client, idp.mint(iss="https://secret-other.example.test/"))

    assert response.status_code == 401
    hints = [m for m in _messages(guard_log) if "another issuer" in m]
    assert len(hints) == 1
    assert "secret-other.example.test" not in "\n".join(_messages(guard_log))


def test_an_anonymous_request_logs_no_bearer_hint(
    ai_enabled, auth_client_factory, external_auth, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        response = _post_mcp(client)

    assert response.status_code == 401
    assert _messages(guard_log) == []


def test_no_hint_without_external_auth(
    ai_enabled, auth_client_factory, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        response = _post_mcp(client, "opaque-access-token-value")

    assert response.status_code == 401
    assert _messages(guard_log) == []


def test_an_accepted_token_logs_the_unchanged_acceptance_line(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    client = auth_client_factory(_build_app())
    with client:
        response = _post_mcp(client, idp.mint())

    assert response.status_code == 200
    assert _messages(guard_log) == [
        f"MCP external token accepted: iss={idp.issuer} sub={idp.subject}"
    ]


# --- what is never logged ----------------------------------------------------


REJECTED_TOKEN_BUILDERS = [
    lambda idp: idp.mint(aud="https://api.example.test/other"),
    lambda idp: idp.mint(sub="idp|someone-else"),
    lambda idp: idp.mint(key=_other_key()),
    lambda idp: idp.mint(exp=LONG_EXPIRED),
    lambda idp: idp.mint(iss="https://other.example.test/"),
    lambda idp: "opaque-access-token-value-0123456789",
]


def test_no_record_contains_a_token_or_exception_text(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    tokens = [build(idp) for build in REJECTED_TOKEN_BUILDERS]
    client = auth_client_factory(_build_app())
    with client:
        for token in tokens:
            _post_mcp(client, token)

    assert _messages(guard_log)
    for record in guard_log.records:
        rendered = record.getMessage() + repr(record.args)
        assert record.exc_info is None
        for token in tokens:
            assert token not in rendered
            for part in token.split("."):
                if len(part) > 20:
                    assert part not in rendered
        # PyJWT exception wording must not leak into the log.
        assert "Signature verification failed" not in rendered
        assert "Invalid audience" not in rendered
        assert "Signature has expired" not in rendered


def test_nothing_is_logged_at_warning_or_above_for_rejected_requests(
    ai_enabled, auth_client_factory, external_auth, idp, guard_log
):
    tokens = [build(idp) for build in REJECTED_TOKEN_BUILDERS]
    client = auth_client_factory(_build_app())
    with client:
        for token in tokens:
            _post_mcp(client, token)

    assert [r for r in guard_log.records if r.levelno >= logging.WARNING] == []
