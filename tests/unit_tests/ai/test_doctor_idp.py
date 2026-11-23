"""``ai.doctor``: the IdP checks, discovery document and JWKS (HTTP mocked)."""

from __future__ import annotations

import httpx
import pytest

# The doctor imports the MCP HTTP wiring (the optional `ai` extra: mcp).
pytest.importorskip("mcp")

from fast_domain.ai.ops.doctor import idp as idp_module
from tests.fixtures.ai_doctor import (
    DISCOVERY_URL,
    JWKS_URL,
    RFC8414_URL,
    World,
    discovery_document,
    healthy_idp,
    make_config,
    make_ec_jwk,
    make_rsa_jwk,
    named,
    one,
    run,
)

# --- discovery ----------------------------------------------------------------


def test_discovery_falls_back_to_the_rfc_8414_document():
    idp = World()
    idp.add("GET", DISCOVERY_URL, status=404)
    idp.add("GET", RFC8414_URL, json=discovery_document())
    idp.add("GET", JWKS_URL, json={"keys": [make_rsa_jwk()]})

    diagnostics = run(make_config(), idp)

    assert idp.seen() == [
        ("GET", DISCOVERY_URL),
        ("GET", RFC8414_URL),
        ("GET", JWKS_URL),
    ]
    discovery = one(diagnostics, "idp discovery")
    assert discovery.level == "ok"
    assert RFC8414_URL in discovery.message
    assert one(diagnostics, "idp issuer").level == "ok"


def test_rfc_8414_url_inserts_the_well_known_segment_before_the_issuer_path():
    urls = idp_module._discovery_urls("https://idp.example.test:8443/tenant/a/")

    assert urls == [
        "https://idp.example.test:8443/tenant/a/.well-known/openid-configuration",
        "https://idp.example.test:8443/.well-known/oauth-authorization-server/tenant/a",
    ]


@pytest.mark.parametrize(
    "first",
    [
        {"status": 404},
        {"status": 500},
        {"status": 200, "content": b"<html>not json</html>"},
        {"status": 200, "json": ["not", "an", "object"]},
        {"error": httpx.ConnectError("boom")},
    ],
    ids=["404", "500", "not-json", "not-an-object", "connect-error"],
)
def test_a_failing_first_document_falls_through_to_the_second(first):
    idp = World()
    idp.add("GET", DISCOVERY_URL, **first)
    idp.add("GET", RFC8414_URL, json=discovery_document())
    idp.add("GET", JWKS_URL, json={"keys": [make_rsa_jwk()]})

    diagnostics = run(make_config(), idp)

    assert one(diagnostics, "idp discovery").level == "ok"


def test_discovery_fails_when_neither_document_loads_but_the_jwks_is_still_checked():
    idp = World()
    idp.add("GET", DISCOVERY_URL, status=404)
    idp.add("GET", RFC8414_URL, error=httpx.ConnectError("boom"))
    idp.add("GET", JWKS_URL, json={"keys": [make_rsa_jwk()]})

    diagnostics = run(make_config(), idp)

    discovery = one(diagnostics, "idp discovery")
    assert discovery.level == "fail"
    assert DISCOVERY_URL in discovery.message and "HTTP 404" in discovery.message
    assert RFC8414_URL in discovery.message and "ConnectError" in discovery.message
    assert one(diagnostics, "idp jwks").level == "ok"
    assert named(diagnostics, "idp issuer") == []


# --- discovery document checks ----------------------------------------------------


def test_issuer_equal_to_the_configured_issuer_is_ok():
    assert one(run(make_config(), healthy_idp()), "idp issuer").level == "ok"


def test_issuer_that_differs_by_a_trailing_slash_fails_and_prints_both():
    diagnostics = run(make_config(), healthy_idp(issuer="https://tenant.example.auth0.com"))

    issuer = one(diagnostics, "idp issuer")
    assert issuer.level == "fail"
    assert "'https://tenant.example.auth0.com'" in issuer.message
    assert "'https://tenant.example.auth0.com/'" in issuer.message


def test_jwks_uri_equal_is_ok_and_different_warns():
    ok = run(make_config(), healthy_idp())
    warn = run(make_config(), healthy_idp(jwks_uri="https://tenant.example.auth0.com/other.json"))

    assert one(ok, "idp jwks_uri").level == "ok"
    assert one(warn, "idp jwks_uri").level == "warn"
    assert "other.json" in one(warn, "idp jwks_uri").message


@pytest.mark.parametrize(
    "methods", [["S256"], ["plain", "S256"]], ids=["only-s256", "with-plain"]
)
def test_pkce_with_s256_is_ok(methods):
    diagnostics = run(make_config(), healthy_idp(code_challenge_methods_supported=methods))

    assert one(diagnostics, "idp pkce").level == "ok"


@pytest.mark.parametrize("methods", [["plain"], [], None, "S256"], ids=["plain", "empty", "absent", "string"])
def test_pkce_without_s256_fails(methods):
    diagnostics = run(make_config(), healthy_idp(code_challenge_methods_supported=methods))

    pkce = one(diagnostics, "idp pkce")
    assert pkce.level == "fail"
    assert "ChatGPT refuses" in pkce.message


@pytest.mark.parametrize(
    "overrides",
    [
        {"authorization_endpoint": None},
        {"token_endpoint": None},
        {"authorization_endpoint": "http://tenant.example.auth0.com/authorize"},
        {"token_endpoint": "/oauth/token"},
        {"token_endpoint": 42},
    ],
    ids=["no-authorize", "no-token", "http-authorize", "relative-token", "not-a-string"],
)
def test_endpoints_must_be_present_https_urls(overrides):
    diagnostics = run(make_config(), healthy_idp(**overrides))

    assert one(diagnostics, "idp endpoints").level == "fail"


def test_endpoints_with_https_urls_are_ok():
    assert one(run(make_config(), healthy_idp()), "idp endpoints").level == "ok"


def test_iss_parameter_supported_reports_the_stable_chatgpt_values():
    diagnostics = run(make_config(), healthy_idp())

    item = one(diagnostics, "idp iss parameter")
    assert item.level == "hint"
    assert "https://chatgpt.com/connector_platform_oauth_redirect" in item.message
    assert "https://chatgpt.com/oauth/client.json" in item.message
    assert "OpenAI documentation read on 2026-11-21" in item.message
    assert "not tested" in item.message


@pytest.mark.parametrize("value", [False, None])
def test_iss_parameter_not_supported_reports_per_callback_values_and_never_fails(value):
    diagnostics = run(
        make_config(),
        healthy_idp(authorization_response_iss_parameter_supported=value),
    )

    item = one(diagnostics, "idp iss parameter")
    assert item.level == "hint"
    assert "per-callback" in item.message
    assert "connector_platform_oauth_redirect" not in item.message
    assert "OpenAI documentation read on 2026-11-21" in item.message


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({}, ["CIMD", "DCR"]),
        ({"registration_endpoint": None}, ["CIMD"]),
        ({"client_id_metadata_document_supported": None}, ["DCR"]),
        (
            {"client_id_metadata_document_supported": None, "registration_endpoint": None},
            ["predefined client only"],
        ),
        (
            {"client_id_metadata_document_supported": False, "registration_endpoint": ""},
            ["predefined client only"],
        ),
    ],
    ids=["both", "cimd", "dcr", "predefined", "falsy-values"],
)
def test_client_registration_is_reported_and_never_fails(overrides, expected):
    diagnostics = run(make_config(), healthy_idp(**overrides))

    item = one(diagnostics, "idp client registration")
    assert item.level == "hint"
    for label in expected:
        assert label in item.message
    if expected == ["CIMD"]:
        assert "DCR" not in item.message
    if expected == ["DCR"]:
        assert "CIMD" not in item.message


def test_offline_access_present_is_ok():
    assert one(run(make_config(), healthy_idp()), "idp offline_access").level == "ok"


@pytest.mark.parametrize("scopes", [["openid"], [], None], ids=["lacks", "empty", "absent"])
def test_offline_access_missing_warns(scopes):
    diagnostics = run(make_config(), healthy_idp(scopes_supported=scopes))

    assert one(diagnostics, "idp offline_access").level == "warn"


# --- jwks ---------------------------------------------------------------------


def test_jwks_reports_the_count_of_usable_rsa_keys():
    idp = healthy_idp()
    no_kid = dict(make_rsa_jwk())
    del no_kid["kid"]
    idp.add("GET", JWKS_URL, json={"keys": [make_rsa_jwk(), make_ec_jwk(), no_kid, "junk"]})

    item = one(run(make_config(), idp), "idp jwks")

    assert item.level == "ok"
    assert "1 RSA key(s) with a kid" in item.message
    assert "4 entries" in item.message


@pytest.mark.parametrize(
    "response",
    [
        {"status": 404},
        {"error": httpx.ConnectError("boom")},
        {"json": ["not", "an", "object"]},
        {"json": {"keys": "nope"}},
        {"json": {"keys": []}},
        {"json": {"keys": [make_ec_jwk()]}},
        {"json": {"keys": [{"kty": "RSA", "kid": "broken", "n": "x", "e": "y"}]}},
    ],
    ids=["404", "connect-error", "not-an-object", "keys-not-a-list", "empty", "no-rsa", "unusable-rsa"],
)
def test_jwks_that_does_not_load_or_has_no_usable_rsa_key_fails(response):
    idp = healthy_idp()
    idp.add("GET", JWKS_URL, **response)

    item = one(run(make_config(), idp), "idp jwks")

    assert item.level == "fail"
