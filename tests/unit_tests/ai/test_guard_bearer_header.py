"""The MCP guard reads the bearer token of the ``Authorization`` header.

The guard reads ``Authorization: Bearer`` to choose between the external IdP
path and the fast-domain path. For every header in ``BEARER_HEADER_CASES`` it
must read the token the table gives; the stream auth resolver is tested with
the same table in ``tests/unit_tests/test_auth_shared_rules.py``. The guard is
driven with raw ASGI scopes, because an HTTP client would normalise or refuse
most of these header values.
"""

from __future__ import annotations

import pytest

# Importing fast_domain.ai.api.* initializes the package that imports the MCP SDK.
pytest.importorskip("mcp")

from starlette.requests import Request

from fast_domain.ai.api import external_auth as external_auth_module
from fast_domain.ai.api.auth_guard import AuthGuardASGIApp
from fast_domain.ai.config import McpExternalAuthConfig
from fast_domain.auth.streaming import extract_stream_auth_tokens
from tests.support.bearer_headers import BEARER_HEADER_CASES, bearer_scope

EXTERNAL_AUTH = McpExternalAuthConfig(
    issuer="https://idp.example.test/",
    jwks_url="https://idp.example.test/.well-known/jwks.json",
    resource="https://api.example.test/mcp",
    allowed_subjects=["idp|operator"],
)


async def _guard_bearer_token(monkeypatch, header_values) -> str | None:
    """Return the bearer token the guard read, or None when it read none.

    The guard accepts external tokens only and the classified issuer is not the
    external one, so every request ends with the 401 of the guard and nothing is
    verified.
    """
    classified: list[str] = []
    sent: list[dict] = []
    child_calls: list[dict] = []

    def classify_bearer(token: str):
        classified.append(token)
        return external_auth_module.UnverifiedBearer(is_jwt=False, issuer=None)

    async def child_app(scope, receive, send):
        child_calls.append(scope)

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    monkeypatch.setattr(external_auth_module, "classify_bearer", classify_bearer)
    guard = AuthGuardASGIApp(
        child_app, EXTERNAL_AUTH, mount_name="store", accept_admin_tokens=False
    )

    await guard(bearer_scope(header_values), receive, send)

    assert child_calls == []
    assert sent[0]["type"] == "http.response.start"
    assert sent[0]["status"] == 401
    assert len(classified) <= 1
    return classified[0] if classified else None


@pytest.mark.parametrize(("header_values", "expected"), BEARER_HEADER_CASES)
async def test_guard_reads_the_bearer_header(
    monkeypatch, test_config, header_values, expected
):
    test_config.auth.enable = True

    assert await _guard_bearer_token(monkeypatch, header_values) == expected


async def test_guard_reads_the_bearer_header_when_bearer_auth_is_disabled(
    monkeypatch, test_config
):
    test_config.auth.enable = True
    test_config.auth.enable_bearer = False
    test_config.auth.enable_cookie = True
    header_values = [b"Bearer abc"]

    guard_token = await _guard_bearer_token(monkeypatch, header_values)
    stream_tokens = extract_stream_auth_tokens(
        Request(bearer_scope(header_values)),
        test_config.auth.resolve_default_mount(),
    )

    assert guard_token == "abc"
    assert stream_tokens == ()
