"""``ai.doctor``: config, IdP metadata and server route checks (HTTP mocked)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import cache
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

# The doctor imports the MCP HTTP wiring (the optional `ai` extra: mcp).
pytest.importorskip("mcp")

from cryptography.hazmat.primitives.asymmetric import ec, rsa
from jwt.algorithms import ECAlgorithm, RSAAlgorithm

from fast_domain.ai.config import AiConfig, McpExternalAuthConfig
from fast_domain.ai.ops import doctor as doctor_module
from fast_domain.ai.ops.doctor import run_ai_doctor
from fast_domain.auth.config import AuthConfig
from fast_domain.cli.formatting import format_diagnostic_lines

ISSUER = "https://tenant.example.auth0.com/"
JWKS_URL = "https://tenant.example.auth0.com/.well-known/jwks.json"
RESOURCE = "https://dev.example.test/mcp"
BASE_URL = "https://dev.example.test"
DISCOVERY_URL = "https://tenant.example.auth0.com/.well-known/openid-configuration"
RFC8414_URL = "https://tenant.example.auth0.com/.well-known/oauth-authorization-server"
METADATA_URL = "https://dev.example.test/.well-known/oauth-protected-resource/mcp"
MCP_URL = "https://dev.example.test/mcp"
CHALLENGE = f'Bearer resource_metadata="{METADATA_URL}"'


# --- test doubles -------------------------------------------------------------


@dataclass
class World:
    """Mock HTTP server: serves registered routes, rejects anything else."""

    routes: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)

    def add(self, method: str, url: str, **response: Any) -> None:
        self.routes[(method, url)] = response

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        key = (request.method, str(request.url))
        if key not in self.routes:
            raise AssertionError(f"unexpected request: {key}")
        spec = dict(self.routes[key])
        error = spec.pop("error", None)
        if error is not None:
            raise error
        status = spec.pop("status", 200)
        return httpx.Response(status, **spec)

    def seen(self) -> list[tuple[str, str]]:
        return [(request.method, str(request.url)) for request in self.requests]


@cache
def _rsa_jwk() -> dict[str, Any]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(RSAAlgorithm.to_jwk(key.public_key()))
    jwk.update({"kid": "rsa-key-1", "use": "sig", "alg": "RS256"})
    return jwk


def _ec_jwk() -> dict[str, Any]:
    key = ec.generate_private_key(ec.SECP256R1())
    jwk = json.loads(ECAlgorithm.to_jwk(key.public_key()))
    jwk.update({"kid": "ec-key-1"})
    return jwk


def discovery_document(**overrides: Any) -> dict[str, Any]:
    document: dict[str, Any] = {
        "issuer": ISSUER,
        "jwks_uri": JWKS_URL,
        "authorization_endpoint": "https://tenant.example.auth0.com/authorize",
        "token_endpoint": "https://tenant.example.auth0.com/oauth/token",
        "code_challenge_methods_supported": ["S256", "plain"],
        "authorization_response_iss_parameter_supported": True,
        "client_id_metadata_document_supported": True,
        "registration_endpoint": "https://tenant.example.auth0.com/oidc/register",
        "scopes_supported": ["openid", "offline_access"],
    }
    document.update(overrides)
    return {name: value for name, value in document.items() if value is not None}


def healthy_idp(**document_overrides: Any) -> World:
    world = World()
    world.add("GET", DISCOVERY_URL, json=discovery_document(**document_overrides))
    world.add("GET", JWKS_URL, json={"keys": [_rsa_jwk()]})
    return world


def healthy_server() -> World:
    world = World()
    world.add(
        "GET",
        METADATA_URL,
        json={
            "resource": RESOURCE,
            "authorization_servers": [ISSUER],
            "bearer_methods_supported": ["header"],
        },
    )
    world.add("POST", MCP_URL, status=401, headers={"www-authenticate": CHALLENGE})
    return world


def make_config(
    *,
    external_auth: McpExternalAuthConfig | None | str = "default",
    exec_env: str = "dev",
    allow_in_production: bool = False,
) -> SimpleNamespace:
    if external_auth == "default":
        external_auth = McpExternalAuthConfig(
            issuer=ISSUER,
            jwks_url=JWKS_URL,
            resource=RESOURCE,
            allowed_subjects=["auth0|operator"],
        )
    return SimpleNamespace(
        ai=AiConfig(
            external_auth=external_auth, allow_in_production=allow_in_production
        ),
        auth=AuthConfig(access_token_issuer="fast_domain-api"),
        exec_env=exec_env,
    )


def run(config, idp: World, *, probe: World | None = None, base_url: str | None = None):
    probe = probe if probe is not None else World()
    with (
        httpx.Client(transport=httpx.MockTransport(idp.handler)) as idp_client,
        httpx.Client(transport=httpx.MockTransport(probe.handler)) as probe_client,
    ):
        return run_ai_doctor(
            config, base_url=base_url, idp_client=idp_client, probe_client=probe_client
        )


def named(diagnostics, name: str):
    return [item for item in diagnostics if item.name == name]


def one(diagnostics, name: str):
    found = named(diagnostics, name)
    assert len(found) == 1, f"{name}: {[(d.level, d.message) for d in found]}"
    return found[0]


def full_run(idp: World | None = None, probe: World | None = None, **kwargs):
    idp = idp if idp is not None else healthy_idp()
    probe = probe if probe is not None else healthy_server()
    return run(make_config(), idp, probe=probe, base_url=BASE_URL, **kwargs)


# --- a healthy setup ----------------------------------------------------------


def test_a_healthy_setup_has_no_failure_or_warning():
    diagnostics = full_run()

    assert [item for item in diagnostics if item.level in ("fail", "warn")] == []
    assert {item.name for item in diagnostics} == {
        "external_auth present",
        "external_auth config",
        "production opt-in",
        "idp discovery",
        "idp issuer",
        "idp jwks_uri",
        "idp pkce",
        "idp endpoints",
        "idp iss parameter",
        "idp client registration",
        "idp offline_access",
        "idp jwks",
        "metadata route",
        "challenge",
        "base-url origin",
    }


def test_only_the_listed_requests_are_made_and_all_are_anonymous():
    idp, probe = healthy_idp(), healthy_server()

    full_run(idp, probe)

    assert idp.seen() == [("GET", DISCOVERY_URL), ("GET", JWKS_URL)]
    assert probe.seen() == [("GET", METADATA_URL), ("POST", MCP_URL)]
    for request in idp.requests + probe.requests:
        assert "authorization" not in request.headers
        assert "cookie" not in request.headers


def test_without_a_base_url_the_server_is_not_probed():
    idp, probe = healthy_idp(), World()

    diagnostics = run(make_config(), idp, probe=probe)

    assert probe.requests == []
    assert named(diagnostics, "metadata route") == []
    assert named(diagnostics, "challenge") == []
    assert named(diagnostics, "base-url origin") == []


# --- external_auth, production ---------------------------------------------------


def test_external_auth_present_fails_when_it_is_missing_and_nothing_is_requested():
    idp, probe = World(), World()

    diagnostics = run(make_config(external_auth=None), idp, probe=probe, base_url=BASE_URL)

    assert one(diagnostics, "external_auth present").level == "fail"
    skipped = one(diagnostics, "idp")
    assert skipped.level == "warn"
    assert "skipped" in skipped.message
    assert idp.requests == [] and probe.requests == []


def test_external_auth_present_is_ok_when_it_is_set():
    diagnostics = full_run()

    assert one(diagnostics, "external_auth present").level == "ok"
    assert one(diagnostics, "external_auth config").level == "ok"


def test_invalid_config_reports_one_line_per_problem_and_skips_the_idp_checks():
    bundle = McpExternalAuthConfig(
        issuer="http://tenant.example.auth0.com/",
        jwks_url=JWKS_URL,
        resource="https://dev.example.test",
        allowed_subjects=[],
    )
    config = make_config(external_auth=bundle)
    expected = bundle.validate(auth_issuer="fast_domain-api", allow_http_loopback=True)
    idp, probe = World(), World()

    diagnostics = run(config, idp, probe=probe, base_url=BASE_URL)

    lines = named(diagnostics, "external_auth config")
    assert len(expected) >= 3
    assert [line.message for line in lines] == expected
    assert {line.level for line in lines} == {"fail"}
    assert one(diagnostics, "idp").level == "warn"
    assert named(diagnostics, "idp discovery") == []
    assert idp.requests == [] and probe.requests == []


@pytest.mark.parametrize(
    ("exec_env", "allow", "level"),
    [
        ("prod", False, "warn"),
        ("prod", True, "ok"),
        ("dev", False, "ok"),
    ],
)
def test_production_opt_in(exec_env, allow, level):
    config = make_config(exec_env=exec_env, allow_in_production=allow)

    diagnostics = run(config, healthy_idp())

    assert one(diagnostics, "production opt-in").level == level


# --- discovery ----------------------------------------------------------------


def test_discovery_falls_back_to_the_rfc_8414_document():
    idp = World()
    idp.add("GET", DISCOVERY_URL, status=404)
    idp.add("GET", RFC8414_URL, json=discovery_document())
    idp.add("GET", JWKS_URL, json={"keys": [_rsa_jwk()]})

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
    urls = doctor_module._discovery_urls("https://idp.example.test:8443/tenant/a/")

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
    idp.add("GET", JWKS_URL, json={"keys": [_rsa_jwk()]})

    diagnostics = run(make_config(), idp)

    assert one(diagnostics, "idp discovery").level == "ok"


def test_discovery_fails_when_neither_document_loads_but_the_jwks_is_still_checked():
    idp = World()
    idp.add("GET", DISCOVERY_URL, status=404)
    idp.add("GET", RFC8414_URL, error=httpx.ConnectError("boom"))
    idp.add("GET", JWKS_URL, json={"keys": [_rsa_jwk()]})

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
    no_kid = dict(_rsa_jwk())
    del no_kid["kid"]
    idp.add("GET", JWKS_URL, json={"keys": [_rsa_jwk(), _ec_jwk(), no_kid, "junk"]})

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
        {"json": {"keys": [_ec_jwk()]}},
        {"json": {"keys": [{"kty": "RSA", "kid": "broken", "n": "x", "e": "y"}]}},
    ],
    ids=["404", "connect-error", "not-an-object", "keys-not-a-list", "empty", "no-rsa", "unusable-rsa"],
)
def test_jwks_that_does_not_load_or_has_no_usable_rsa_key_fails(response):
    idp = healthy_idp()
    idp.add("GET", JWKS_URL, **response)

    item = one(run(make_config(), idp), "idp jwks")

    assert item.level == "fail"


# --- this server (--base-url) ---------------------------------------------------


def test_metadata_route_with_the_expected_document_is_ok():
    assert one(full_run(), "metadata route").level == "ok"


@pytest.mark.parametrize(
    "response",
    [
        {"status": 404},
        {"error": httpx.ConnectError("boom")},
        {"content": b"<html></html>"},
        {"json": {"resource": "https://dev.example.test/other", "authorization_servers": [ISSUER]}},
        {"json": {"resource": RESOURCE, "authorization_servers": ["https://other.example.test/"]}},
        {"json": {"resource": RESOURCE, "authorization_servers": [ISSUER, "https://other.example.test/"]}},
        {"json": {"resource": RESOURCE}},
    ],
    ids=["404", "connect-error", "not-json", "resource", "server", "extra-server", "missing-servers"],
)
def test_metadata_route_that_is_missing_or_differs_fails(response):
    probe = healthy_server()
    probe.add("GET", METADATA_URL, **response)

    assert one(full_run(probe=probe), "metadata route").level == "fail"


def test_challenge_with_the_expected_resource_metadata_is_ok():
    item = one(full_run(), "challenge")

    assert item.level == "ok"
    assert "redirect" not in item.message


@pytest.mark.parametrize(
    "response",
    [
        {"status": 200},
        {"status": 403, "headers": {"www-authenticate": CHALLENGE}},
        {"status": 401},
        {"status": 401, "headers": {"www-authenticate": "Bearer"}},
        {
            "status": 401,
            "headers": {
                "www-authenticate": 'Bearer resource_metadata="https://other.example.test/.well-known/oauth-protected-resource/mcp"'
            },
        },
        {"status": 404},
        {"error": httpx.ConnectError("boom")},
    ],
    ids=["200", "403", "no-header", "bare-bearer", "other-metadata-url", "404", "connect-error"],
)
def test_challenge_that_is_not_the_expected_401_fails(response):
    probe = healthy_server()
    probe.add("POST", MCP_URL, **response)

    assert one(full_run(probe=probe), "challenge").level == "fail"


def test_the_slash_redirect_of_the_mount_is_followed_once():
    probe = healthy_server()
    probe.add("POST", MCP_URL, status=307, headers={"location": "http://dev.example.test/mcp/"})
    probe.add(
        "POST", f"{MCP_URL}/", status=401, headers={"www-authenticate": CHALLENGE}
    )

    item = one(full_run(probe=probe), "challenge")

    assert item.level == "warn"
    assert "/mcp/" in item.message
    assert "redirected" in item.message
    assert "forwarder" in item.message
    assert "does not follow redirects" in item.message
    assert probe.seen() == [("GET", METADATA_URL), ("POST", MCP_URL), ("POST", f"{MCP_URL}/")]


@pytest.mark.parametrize(
    "location",
    [
        "https://evil.example.test/elsewhere",
        "https://dev.example.test/other/",
        "https://dev.example.test/mcp",
        "",
    ],
)
def test_other_redirects_are_not_followed(location):
    probe = healthy_server()
    probe.add("POST", MCP_URL, status=307, headers={"location": location})

    item = one(full_run(probe=probe), "challenge")

    assert item.level == "fail"
    assert "HTTP 307" in item.message
    assert probe.seen() == [("GET", METADATA_URL), ("POST", MCP_URL)]


def test_a_slash_redirect_that_does_not_lead_to_the_challenge_fails():
    probe = healthy_server()
    probe.add("POST", MCP_URL, status=307, headers={"location": "https://dev.example.test/mcp/"})
    probe.add("POST", f"{MCP_URL}/", status=200)

    assert one(full_run(probe=probe), "challenge").level == "fail"


def test_base_url_origin_equal_to_the_resource_origin_is_ok():
    assert one(full_run(), "base-url origin").level == "ok"


def test_base_url_origin_differing_from_the_resource_warns():
    probe = World()
    probe.add(
        "GET",
        "http://127.0.0.1:8000/.well-known/oauth-protected-resource/mcp",
        json={"resource": RESOURCE, "authorization_servers": [ISSUER]},
    )
    probe.add(
        "POST",
        "http://127.0.0.1:8000/mcp",
        status=401,
        headers={"www-authenticate": CHALLENGE},
    )

    diagnostics = run(make_config(), healthy_idp(), probe=probe, base_url="http://127.0.0.1:8000/")

    item = one(diagnostics, "base-url origin")
    assert item.level == "warn"
    assert "http://127.0.0.1:8000" in item.message
    assert "https://dev.example.test" in item.message
    assert one(diagnostics, "metadata route").level == "ok"
    assert one(diagnostics, "challenge").level == "ok"


@pytest.mark.parametrize("base_url", ["not-a-url", "ftp://dev.example.test", "//dev.example.test", "http://"])
def test_an_invalid_base_url_fails_without_probing(base_url):
    probe = World()

    diagnostics = run(make_config(), healthy_idp(), probe=probe, base_url=base_url)

    assert one(diagnostics, "base-url").level == "fail"
    assert probe.requests == []
    assert named(diagnostics, "metadata route") == []


def test_base_url_checks_are_skipped_with_the_idp_checks_when_the_config_is_invalid():
    bundle = McpExternalAuthConfig()
    probe = World()

    diagnostics = run(make_config(external_auth=bundle), World(), probe=probe, base_url=BASE_URL)

    assert probe.requests == []
    assert one(diagnostics, "idp").level == "warn"


# --- output safety ----------------------------------------------------------------


def _render(diagnostics) -> str:
    return "\n".join(format_diagnostic_lines(diagnostics))


def test_output_never_contains_key_material():
    jwk = _rsa_jwk()
    ec_jwk = _ec_jwk()
    idp = healthy_idp()
    idp.add("GET", JWKS_URL, json={"keys": [jwk, ec_jwk]})

    output = _render(full_run(idp=idp))

    assert jwk["n"] not in output
    assert jwk["e"] not in output
    assert ec_jwk["x"] not in output
    assert ec_jwk["y"] not in output
    assert "rsa-key-1" not in output
    assert "ec-key-1" not in output
    assert "BEGIN" not in output


def test_remote_values_are_printed_with_repr_and_truncated():
    hostile = "https://evil.example.test/" + "a" * 500 + "\nforged [ok] line"
    diagnostics = run(
        make_config(),
        healthy_idp(
            issuer=hostile,
            jwks_uri=hostile,
            code_challenge_methods_supported=[hostile],
            authorization_endpoint=hostile,
            registration_endpoint=hostile,
        ),
    )

    for item in diagnostics:
        assert "\n" not in item.message
    assert "a" * 201 not in _render(diagnostics)
    assert "forged [ok] line" not in _render(diagnostics)
    assert "\\nforged" not in _render(diagnostics)  # cut off before the newline


def test_a_newline_in_a_short_remote_value_is_escaped():
    diagnostics = run(make_config(), healthy_idp(issuer="https://x.example.test/\nforged"))

    message = one(diagnostics, "idp issuer").message
    assert "\n" not in message
    assert "\\nforged" in message


# --- default clients ----------------------------------------------------------------


def test_the_idp_requests_use_the_auth_egress_profile_without_redirects(monkeypatch):
    calls: list[dict[str, Any]] = []
    world = healthy_idp()

    def fake_build(**kwargs):
        calls.append(kwargs)
        return httpx.Client(transport=httpx.MockTransport(world.handler))

    monkeypatch.setattr(doctor_module, "build_routed_httpx_client", fake_build)

    diagnostics = run_ai_doctor(make_config())

    assert calls == [{"profile": "auth", "timeout": 10.0, "follow_redirects": False}]
    assert one(diagnostics, "idp discovery").level == "ok"


def test_the_base_url_probe_uses_a_plain_client_without_redirects():
    client = doctor_module._build_probe_client()
    try:
        assert client.follow_redirects is False
        assert client.timeout == httpx.Timeout(5.0)
    finally:
        client.close()


def test_a_client_built_by_the_doctor_is_closed_but_an_injected_one_is_not(monkeypatch):
    built = httpx.Client(transport=httpx.MockTransport(healthy_idp().handler))
    monkeypatch.setattr(doctor_module, "build_routed_httpx_client", lambda **_: built)

    run_ai_doctor(make_config())

    assert built.is_closed

    injected = httpx.Client(transport=httpx.MockTransport(healthy_idp().handler))
    run_ai_doctor(make_config(), idp_client=injected)
    assert not injected.is_closed
    injected.close()


# --- the invoke task ----------------------------------------------------------------


def _patch_doctor(monkeypatch, diagnostics, captured=None):
    config = SimpleNamespace()
    monkeypatch.setattr("fast_domain.config.config", config)

    def fake_run(received_config, **kwargs):
        if captured is not None:
            captured.update(kwargs, config=received_config)
        return diagnostics

    monkeypatch.setattr("fast_domain.ai.ops.run_ai_doctor", fake_run)
    return config


def test_task_prints_the_diagnostics_and_forwards_the_base_url(monkeypatch, capsys):
    from fast_domain.ai.tasks.ai import doctor
    from fast_domain.auth.ops import Diagnostic

    captured: dict[str, Any] = {}
    config = _patch_doctor(
        monkeypatch, [Diagnostic("ok", "idp pkce", "includes S256")], captured
    )

    doctor.body(object(), base_url=BASE_URL, no_color=True)

    assert "[ok] idp pkce: includes S256" in capsys.readouterr().out
    assert captured == {"base_url": BASE_URL, "config": config}


@pytest.mark.parametrize(
    ("levels", "strict", "exits"),
    [
        (["ok", "fail"], True, True),
        (["ok", "warn", "hint"], True, False),
        (["ok", "fail"], False, False),
    ],
    ids=["strict-fail", "strict-warn-only", "lenient-fail"],
)
def test_task_strict_exit_code(monkeypatch, capsys, levels, strict, exits):
    from fast_domain.ai.tasks.ai import doctor
    from fast_domain.auth.ops import Diagnostic

    diagnostics = [Diagnostic(level, f"check {i}", "message") for i, level in enumerate(levels)]
    _patch_doctor(monkeypatch, diagnostics)

    if exits:
        with pytest.raises(SystemExit) as excinfo:
            doctor.body(object(), strict=strict)
        assert excinfo.value.code == 1
    else:
        doctor.body(object(), strict=strict)
    capsys.readouterr()


def test_task_no_color_forces_plain_output(monkeypatch, capsys):
    from fast_domain.ai.tasks.ai import doctor
    from fast_domain.auth.ops import Diagnostic

    _patch_doctor(monkeypatch, [Diagnostic("warn", "idp offline_access", "missing")])
    monkeypatch.setattr("fast_domain.ai.tasks.ai.should_use_color", lambda **kw: kw["color"] is not False)

    doctor.body(object(), no_color=True)

    output = capsys.readouterr().out
    assert "[warn] idp offline_access: missing" in output
    assert "\033[" not in output


def test_task_is_not_exposed_through_the_invoke_api():
    from fast_domain.ai.tasks.ai import doctor

    assert doctor.api_enabled is False


# --- registration through the ai feature declaration --------------------------------


def test_ai_tasks_are_declared_for_the_ai_feature_only():
    from fast_domain.config import FastDomainConfig

    config = FastDomainConfig()
    config.tasks.enable = False
    config.tasks.task_packages = None
    config.ai.enable = False
    assert "fast_domain.ai.tasks" not in config.get_task_packages()

    config.ai.enable = True
    assert "fast_domain.ai.tasks" in config.get_task_packages()


def test_the_doctor_is_registered_as_ai_doctor(monkeypatch):
    from invoke import Program

    from fast_domain.config import config
    from fast_domain.invoke.loader import load_tasks_from_config

    monkeypatch.setattr(config.tasks, "task_packages", None)
    monkeypatch.setattr(config.tasks, "enable", False)
    monkeypatch.setattr(config.auth, "enable", False)
    monkeypatch.setattr(config.arq, "enable", False)
    monkeypatch.setattr(config.info, "enable", False)
    monkeypatch.setattr(config.assets, "enable", False)
    monkeypatch.setattr(config.ai, "enable", True)

    result = load_tasks_from_config()
    collection = result.namespace if isinstance(result, Program) else result

    assert "ai.doctor" in collection.task_names
