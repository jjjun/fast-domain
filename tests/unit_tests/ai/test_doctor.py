"""``ai.doctor``: config, IdP metadata and server route checks (HTTP mocked)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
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

from fast_domain.ai.api.protected_resource import public_paths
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


EXPOSURE_FIXED_PATHS = {"/openapi.json", "/docs", "/redoc"}


def is_exposure_request(request: httpx.Request) -> bool:
    path = request.url.path
    return request.method == "GET" and (
        "ai-doctor-probe" in path or path in EXPOSURE_FIXED_PATHS
    )


@dataclass
class World:
    """Mock HTTP server: serves registered routes, then ``fallback``, else rejects."""

    routes: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)
    fallback: Callable[[httpx.Request], httpx.Response] | None = None

    def add(self, method: str, url: str, **response: Any) -> None:
        self.routes[(method, url)] = response

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        key = (request.method, str(request.url))
        if key not in self.routes:
            if self.fallback is not None:
                return self.fallback(request)
            raise AssertionError(f"unexpected request: {key}")
        spec = dict(self.routes[key])
        error = spec.pop("error", None)
        if error is not None:
            raise error
        status = spec.pop("status", 200)
        return httpx.Response(status, **spec)

    def seen(self) -> list[tuple[str, str]]:
        return [(request.method, str(request.url)) for request in self.requests]

    def seen_checks(self) -> list[tuple[str, str]]:
        """``seen()`` without the exposure probes."""
        return [
            (request.method, str(request.url))
            for request in self.requests
            if not is_exposure_request(request)
        ]

    def exposure_requests(self) -> list[httpx.Request]:
        return [request for request in self.requests if is_exposure_request(request)]


def server_answer(request: httpx.Request) -> httpx.Response:
    """What the server itself answers for a path that is not public: static bodies."""
    path = request.url.path
    if path == "/openapi.json":
        return httpx.Response(200, json={"openapi": "3.1.0"})
    if path in ("/docs", "/redoc"):
        return httpx.Response(200, content=f"<html>{path}</html>".encode())
    return httpx.Response(404, json={"detail": "Not Found"})


def blocked(request: httpx.Request) -> httpx.Response:
    """What a forwarder answers for a path it does not pass: its own response."""
    return httpx.Response(404, content=b"no route")


def forward_when(predicate: Callable[[str], bool]) -> Callable[[httpx.Request], httpx.Response]:
    """A forwarder that passes the paths ``predicate`` accepts to the server."""

    def fallback(request: httpx.Request) -> httpx.Response:
        if predicate(request.url.path):
            return server_answer(request)
        return blocked(request)

    return fallback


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


def healthy_server(fallback: Callable[[httpx.Request], httpx.Response] = blocked) -> World:
    """The public host: an exact forwarder in front of a healthy server."""
    world = World(fallback=fallback)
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
    resource: str = RESOURCE,
    docs_url: str | None = "/docs",
    redoc_url: str | None = "/redoc",
    openapi_url: str | None = "/openapi.json",
) -> SimpleNamespace:
    if external_auth == "default":
        external_auth = McpExternalAuthConfig(
            issuer=ISSUER,
            jwks_url=JWKS_URL,
            resource=resource,
            allowed_subjects=["auth0|operator"],
        )
    return SimpleNamespace(
        ai=AiConfig(
            external_auth=external_auth, allow_in_production=allow_in_production
        ),
        auth=AuthConfig(access_token_issuer="fast_domain-api"),
        exec_env=exec_env,
        server_port="8110",
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_url=openapi_url,
    )


def run(
    config,
    idp: World,
    *,
    probe: World | None = None,
    base_url: str | None = None,
    local: World | None = None,
    local_url: str | None = None,
):
    probe = probe if probe is not None else World()
    local = local if local is not None else World(fallback=server_answer)
    with (
        httpx.Client(transport=httpx.MockTransport(idp.handler)) as idp_client,
        httpx.Client(transport=httpx.MockTransport(probe.handler)) as probe_client,
        httpx.Client(transport=httpx.MockTransport(local.handler)) as local_client,
    ):
        return run_ai_doctor(
            config,
            base_url=base_url,
            local_url=local_url,
            idp_client=idp_client,
            probe_client=probe_client,
            local_client=local_client,
        )


def named(diagnostics, name: str):
    return [item for item in diagnostics if item.name == name]


def one(diagnostics, name: str):
    found = named(diagnostics, name)
    assert len(found) == 1, f"{name}: {[(d.level, d.message) for d in found]}"
    return found[0]


def full_run(
    idp: World | None = None,
    probe: World | None = None,
    *,
    config: SimpleNamespace | None = None,
    base_url: str = BASE_URL,
    **kwargs,
):
    idp = idp if idp is not None else healthy_idp()
    probe = probe if probe is not None else healthy_server()
    config = config if config is not None else make_config()
    return run(config, idp, probe=probe, base_url=base_url, **kwargs)


# --- a healthy setup ----------------------------------------------------------


def test_a_healthy_setup_has_no_failure_or_warning():
    diagnostics = full_run()

    assert [item for item in diagnostics if item.level in ("fail", "warn")] == []
    assert {item.name for item in diagnostics} == {
        "external_auth present",
        "external_auth config",
        "production opt-in",
        "public paths",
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
        "exposure",
    }


def test_only_the_listed_requests_are_made_and_all_are_anonymous():
    idp, probe, local = healthy_idp(), healthy_server(), World(fallback=server_answer)

    full_run(idp, probe, local=local)

    assert idp.seen() == [("GET", DISCOVERY_URL), ("GET", JWKS_URL)]
    assert probe.seen_checks() == [("GET", METADATA_URL), ("POST", MCP_URL)]
    assert len(probe.exposure_requests()) == len(local.requests) == 6
    for request in idp.requests + probe.requests + local.requests:
        assert "authorization" not in request.headers
        assert "cookie" not in request.headers


def test_without_a_base_url_the_server_is_not_probed():
    idp, probe, local = healthy_idp(), World(), World()

    diagnostics = run(make_config(), idp, probe=probe, local=local)

    assert probe.requests == []
    assert local.requests == []
    assert named(diagnostics, "metadata route") == []
    assert named(diagnostics, "challenge") == []
    assert named(diagnostics, "base-url origin") == []
    assert named(diagnostics, "exposure") == []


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
    assert probe.seen_checks() == [
        ("GET", METADATA_URL),
        ("POST", MCP_URL),
        ("POST", f"{MCP_URL}/"),
    ]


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
    assert probe.seen_checks() == [("GET", METADATA_URL), ("POST", MCP_URL)]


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


# --- public paths -------------------------------------------------------------------

METADATA_PATH = "/.well-known/oauth-protected-resource/mcp"
NONCE = re.compile(r"ai-doctor-probe-([0-9a-f]{16})")


@pytest.mark.parametrize("base_url", [None, BASE_URL], ids=["without-base-url", "with-base-url"])
def test_public_paths_are_printed_for_a_valid_bundle(base_url):
    diagnostics = full_run(base_url=base_url)

    item = one(diagnostics, "public paths")
    assert item.level == "hint"
    assert f"exactly /mcp and {METADATA_PATH}" in item.message
    assert "no other path" in item.message


@pytest.mark.parametrize(
    "bundle", [None, McpExternalAuthConfig()], ids=["missing", "invalid"]
)
def test_public_paths_are_not_printed_without_a_valid_bundle(bundle):
    diagnostics = run(make_config(external_auth=bundle), World())

    assert named(diagnostics, "public paths") == []


@pytest.mark.parametrize(
    ("resource", "expected"),
    [
        (RESOURCE, ("/mcp", METADATA_PATH)),
        (
            "https://dev.example.test/api/mcp",
            ("/api/mcp", "/.well-known/oauth-protected-resource/api/mcp"),
        ),
    ],
    ids=["one-segment", "multi-segment"],
)
def test_public_paths_returns_the_mcp_path_and_the_metadata_path(resource, expected):
    bundle = McpExternalAuthConfig(
        issuer=ISSUER,
        jwks_url=JWKS_URL,
        resource=resource,
        allowed_subjects=["auth0|operator"],
    )

    assert public_paths(bundle) == expected


# --- exposure (--base-url) ----------------------------------------------------------


def exposure(diagnostics):
    return one(diagnostics, "exposure")


def raise_connect_error(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("boom")


def test_an_exact_forwarder_is_ok_and_names_the_count():
    diagnostics = full_run()

    item = exposure(diagnostics)
    assert item.level == "ok"
    assert "6 other path(s)" in item.message
    names = [line.name for line in diagnostics]
    assert names.index("exposure") > names.index("base-url origin")


def test_a_catch_all_forwarder_fails_and_lists_the_forwarded_paths():
    item = exposure(full_run(probe=healthy_server(fallback=server_answer)))

    assert item.level == "fail"
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert f"{path} (HTTP 200)" in item.message
    assert re.search(r"/ai-doctor-probe-[0-9a-f]{16} \(HTTP 404\)", item.message)
    assert f"exactly /mcp and {METADATA_PATH}" in item.message


def test_only_the_openapi_url_forwarded_fails_and_lists_that_path_only():
    probe = healthy_server(fallback=forward_when(lambda path: path == "/openapi.json"))

    item = exposure(full_run(probe=probe))

    assert item.level == "fail"
    assert "/openapi.json (HTTP 200)" in item.message
    assert "/docs" not in item.message
    assert "/redoc" not in item.message
    assert "ai-doctor-probe" not in item.message


@pytest.mark.parametrize(
    ("predicate", "listed"),
    [
        (lambda path: path.startswith("/mcp"), r"/mcp-ai-doctor-probe-[0-9a-f]{16} \(HTTP 404\)"),
        (lambda path: path.endswith("/mcp"), r"/ai-doctor-probe-[0-9a-f]{16}/mcp \(HTTP 404\)"),
    ],
    ids=["prefix", "suffix"],
)
def test_only_a_near_miss_forwarded_warns(predicate, listed):
    item = exposure(full_run(probe=healthy_server(fallback=forward_when(predicate))))

    assert item.level == "warn"
    assert "prefix or a suffix" in item.message
    assert re.search(listed, item.message)
    assert item.message.count("ai-doctor-probe") == 1


def test_an_other_probe_and_a_near_miss_forwarded_fail_and_list_both():
    probe = healthy_server(
        fallback=forward_when(lambda path: path == "/openapi.json" or path.startswith("/mcp"))
    )

    item = exposure(full_run(probe=probe))

    assert item.level == "fail"
    assert "/openapi.json (HTTP 200)" in item.message
    assert re.search(r"/mcp-ai-doctor-probe-[0-9a-f]{16} \(HTTP 404\)", item.message)


def _other_body(request: httpx.Request) -> httpx.Response:
    return httpx.Response(server_answer(request).status_code, content=b"another body")


def _other_status(request: httpx.Request) -> httpx.Response:
    answer = server_answer(request)
    return httpx.Response(answer.status_code + 1, content=answer.content)


@pytest.mark.parametrize(
    "fallback", [_other_body, _other_status], ids=["same-status-other-body", "same-body-other-status"]
)
def test_a_probe_is_forwarded_only_when_status_and_body_both_equal(fallback):
    item = exposure(full_run(probe=healthy_server(fallback=fallback)))

    assert item.level == "ok"


@pytest.mark.parametrize(
    "error",
    [httpx.ConnectError("boom"), httpx.ReadTimeout("slow")],
    ids=["connect-error", "read-timeout"],
)
def test_a_public_probe_that_raises_is_not_forwarded(error):
    def fallback(request):
        raise error

    item = exposure(full_run(probe=healthy_server(fallback=fallback)))

    assert item.level == "ok"
    assert "6 other path(s)" in item.message


def test_a_local_server_that_is_not_reachable_warns_and_sends_no_public_probe():
    local = World(fallback=raise_connect_error)
    probe = healthy_server()

    item = exposure(full_run(probe=probe, local=local))

    assert item.level == "warn"
    assert "http://127.0.0.1:8110" in item.message
    assert "--local-url" in item.message
    assert "ConnectError" in item.message
    assert probe.exposure_requests() == []


@pytest.mark.parametrize("host", ["127.0.0.1:8000", "localhost:8000", "[::1]:8000"])
def test_a_loopback_base_url_is_not_checked(host):
    base = f"http://{host}"
    config = make_config(resource=f"{base}/mcp")
    probe, local = World(fallback=blocked), World(fallback=server_answer)

    diagnostics = full_run(probe=probe, local=local, config=config, base_url=base)

    assert exposure(diagnostics).level == "hint"
    assert "not checked" in exposure(diagnostics).message
    assert probe.exposure_requests() == []
    assert local.requests == []


def test_a_base_url_equal_to_the_local_origin_is_not_checked():
    probe, local = healthy_server(), World(fallback=server_answer)

    diagnostics = full_run(probe=probe, local=local, local_url=f"{BASE_URL}/")

    assert exposure(diagnostics).level == "hint"
    assert probe.exposure_requests() == []
    assert local.requests == []


def test_a_base_url_with_another_origin_than_the_resource_is_not_checked():
    probe, local = World(fallback=blocked), World(fallback=server_answer)

    diagnostics = full_run(probe=probe, local=local, base_url="https://other.example.test")

    item = exposure(diagnostics)
    assert item.level == "hint"
    assert "https://other.example.test" in item.message
    assert "https://dev.example.test" in item.message
    assert probe.exposure_requests() == []
    assert local.requests == []


@pytest.mark.parametrize(
    "local_url", ["not-a-url", "ftp://127.0.0.1:8110", "//127.0.0.1:8110", "http://"]
)
def test_an_invalid_local_url_fails_and_sends_no_exposure_request(local_url):
    probe, local = healthy_server(), World(fallback=server_answer)

    diagnostics = full_run(probe=probe, local=local, local_url=local_url)

    item = one(diagnostics, "local-url")
    assert item.level == "fail"
    assert "--local-url" in item.message
    assert named(diagnostics, "exposure") == []
    assert probe.exposure_requests() == []
    assert local.requests == []


def test_a_local_url_is_only_checked_with_a_base_url():
    diagnostics = run(make_config(), healthy_idp(), local_url="not-a-url")

    assert named(diagnostics, "local-url") == []
    assert named(diagnostics, "exposure") == []


def test_the_local_url_defaults_to_the_server_port_and_may_be_given():
    default_local, given_local = World(fallback=server_answer), World(fallback=server_answer)

    full_run(local=default_local)
    full_run(local=given_local, local_url="http://127.0.0.1:9000/")

    assert {str(request.url.copy_with(path="/")) for request in default_local.requests} == {
        "http://127.0.0.1:8110/"
    }
    assert {str(request.url.copy_with(path="/")) for request in given_local.requests} == {
        "http://127.0.0.1:9000/"
    }
    assert str(given_local.requests[0].url).startswith("http://127.0.0.1:9000/ai-doctor-probe-")


def test_a_docs_url_set_to_none_is_not_probed():
    local = World(fallback=server_answer)

    full_run(config=make_config(docs_url=None), local=local)

    paths = {request.url.path for request in local.requests}
    assert "/docs" not in paths
    assert {"/redoc", "/openapi.json"} <= paths


def test_without_any_docs_url_only_the_unknown_path_and_the_near_misses_are_probed():
    local = World(fallback=server_answer)
    config = make_config(docs_url=None, redoc_url=None, openapi_url=None)

    item = exposure(full_run(config=config, local=local))

    assert len(local.requests) == 3
    assert item.level == "ok"
    assert "3 other path(s)" in item.message


def test_a_two_segment_mcp_path_sends_the_sibling_probe():
    config = make_config(resource="https://dev.example.test/api/mcp")
    local = World(fallback=server_answer)

    full_run(probe=World(fallback=blocked), local=local, config=config)

    paths = [request.url.path for request in local.requests]
    nonce = NONCE.search(paths[0]).group(1)
    assert len(paths) == len(set(paths)) == 7
    assert set(paths) == {
        f"/ai-doctor-probe-{nonce}",
        f"/api/ai-doctor-probe-{nonce}",
        "/openapi.json",
        "/docs",
        "/redoc",
        f"/api/mcp-ai-doctor-probe-{nonce}",
        f"/ai-doctor-probe-{nonce}/api/mcp",
    }


def test_a_one_segment_mcp_path_does_not_send_the_sibling_probe_twice():
    local = World(fallback=server_answer)

    full_run(local=local)

    paths = [request.url.path for request in local.requests]
    nonce = NONCE.search(paths[0]).group(1)
    assert len(paths) == len(set(paths)) == 6
    assert set(paths) == {
        f"/ai-doctor-probe-{nonce}",
        "/openapi.json",
        "/docs",
        "/redoc",
        f"/mcp-ai-doctor-probe-{nonce}",
        f"/ai-doctor-probe-{nonce}/mcp",
    }


def test_a_server_that_answers_every_probe_with_an_empty_body_is_not_checked():
    local = World(fallback=lambda request: httpx.Response(404))
    probe = healthy_server()

    item = exposure(full_run(probe=probe, local=local))

    assert item.level == "warn"
    assert "empty body" in item.message
    assert probe.exposure_requests() == []


def test_a_probe_with_an_empty_local_body_is_skipped():
    def local_fallback(request):
        if request.url.path == "/docs":
            return httpx.Response(200)
        return server_answer(request)

    probe = healthy_server(fallback=server_answer)

    item = exposure(full_run(probe=probe, local=World(fallback=local_fallback)))

    assert item.level == "fail"
    assert "/docs" not in item.message
    assert "/docs" not in [request.url.path for request in probe.requests]


def _nonces(world: World) -> set[str]:
    found = (NONCE.search(request.url.path) for request in world.requests)
    return {match.group(1) for match in found if match}


def test_one_run_uses_one_nonce_and_two_runs_use_different_ones():
    first_local, first_probe = World(fallback=server_answer), healthy_server()
    second_local, second_probe = World(fallback=server_answer), healthy_server()

    full_run(probe=first_probe, local=first_local)
    full_run(probe=second_probe, local=second_local)

    first, second = _nonces(first_local), _nonces(second_local)
    assert len(first) == 1 and _nonces(first_probe) == first
    assert len(second) == 1 and _nonces(second_probe) == second
    assert first != second


def test_exposure_requests_are_anonymous_gets_and_no_redirect_is_followed():
    def redirect(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            307,
            headers={"location": "/elsewhere", "set-cookie": "session=abc"},
            content=b"moved",
        )

    probe, local = healthy_server(fallback=redirect), World(fallback=redirect)
    with (
        httpx.Client(transport=httpx.MockTransport(healthy_idp().handler)) as idp_client,
        httpx.Client(
            transport=httpx.MockTransport(probe.handler), follow_redirects=True
        ) as probe_client,
        httpx.Client(
            transport=httpx.MockTransport(local.handler), follow_redirects=True
        ) as local_client,
    ):
        diagnostics = run_ai_doctor(
            make_config(),
            base_url=BASE_URL,
            idp_client=idp_client,
            probe_client=probe_client,
            local_client=local_client,
        )

    assert exposure(diagnostics).level == "fail"
    for world in (probe, local):
        requests = world.exposure_requests()
        assert len(requests) == 6
        assert {request.method for request in requests} == {"GET"}
        for request in requests:
            assert "authorization" not in request.headers
            assert "cookie" not in request.headers
        assert "/elsewhere" not in [request.url.path for request in world.requests]


@pytest.mark.parametrize("forwarded", [True, False], ids=["forwarded", "not-forwarded"])
def test_no_probe_body_or_header_value_is_printed(forwarded):
    marker = "MARKER-7f3a9c"

    def leaking(request: httpx.Request) -> httpx.Response:
        answer = server_answer(request)
        return httpx.Response(
            answer.status_code,
            content=answer.content + marker.encode(),
            headers={"x-leak": marker, "set-cookie": f"leak={marker}"},
        )

    def other_leaking(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404, content=marker.encode(), headers={"x-leak": marker, "location": f"/{marker}"}
        )

    probe = healthy_server(fallback=leaking if forwarded else other_leaking)

    diagnostics = full_run(probe=probe, local=World(fallback=leaking))

    assert exposure(diagnostics).level == ("fail" if forwarded else "ok")
    assert marker not in _render(diagnostics)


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


def test_the_local_client_ignores_the_environment_and_does_not_follow_redirects():
    client = doctor_module._build_local_client()
    try:
        assert client.trust_env is False
        assert client.follow_redirects is False
        assert client.timeout == httpx.Timeout(5.0)
    finally:
        client.close()


def test_the_local_client_built_by_the_doctor_is_closed_but_an_injected_one_is_not(monkeypatch):
    local = World(fallback=server_answer)
    built = httpx.Client(transport=httpx.MockTransport(local.handler))
    monkeypatch.setattr(doctor_module, "_build_local_client", lambda: built)

    def doctor_run(**clients):
        with (
            httpx.Client(transport=httpx.MockTransport(healthy_idp().handler)) as idp_client,
            httpx.Client(transport=httpx.MockTransport(healthy_server().handler)) as probe_client,
        ):
            return run_ai_doctor(
                make_config(),
                base_url=BASE_URL,
                idp_client=idp_client,
                probe_client=probe_client,
                **clients,
            )

    doctor_run()

    assert built.is_closed
    assert local.requests

    injected = httpx.Client(transport=httpx.MockTransport(local.handler))
    doctor_run(local_client=injected)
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
    assert captured == {"base_url": BASE_URL, "local_url": None, "config": config}


def test_task_forwards_the_local_url(monkeypatch, capsys):
    from fast_domain.ai.tasks.ai import doctor

    captured: dict[str, Any] = {}
    config = _patch_doctor(monkeypatch, [], captured)

    doctor.body(object(), base_url=BASE_URL, local_url="http://127.0.0.1:9000")

    capsys.readouterr()
    assert captured == {
        "base_url": BASE_URL,
        "local_url": "http://127.0.0.1:9000",
        "config": config,
    }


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
