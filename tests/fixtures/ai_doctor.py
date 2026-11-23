"""Test doubles and builders shared by the ``ai.doctor`` unit tests.

``tests/unit_tests/ai/test_doctor_*.py`` import this module after their
``pytest.importorskip("mcp")``. Like ``tests/fixtures/ai_http.py`` it imports
neither ``mcp`` nor ``fast_domain.ai.api`` at module level: ``run`` imports the
doctor when it is called.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache
from types import SimpleNamespace
from typing import Any

import httpx
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from jwt.algorithms import ECAlgorithm, RSAAlgorithm

from fast_domain.ai.config import AiConfig, McpExternalAuthConfig, McpMount
from fast_domain.auth.config import AuthConfig
from fast_domain.cli.formatting import format_diagnostic_lines

ISSUER = "https://tenant.example.auth0.com/"
JWKS_URL = "https://tenant.example.auth0.com/.well-known/jwks.json"
RESOURCE = "https://dev.example.test/mcp"
BASE_URL = "https://dev.example.test"
DISCOVERY_URL = "https://tenant.example.auth0.com/.well-known/openid-configuration"
RFC8414_URL = "https://tenant.example.auth0.com/.well-known/oauth-authorization-server"
METADATA_PATH = "/.well-known/oauth-protected-resource/mcp"
METADATA_URL = "https://dev.example.test/.well-known/oauth-protected-resource/mcp"
MCP_URL = "https://dev.example.test/mcp"
CHALLENGE = f'Bearer resource_metadata="{METADATA_URL}"'
NONCE = re.compile(r"ai-doctor-probe-([0-9a-f]{16})")

SHOP_ISSUER = "https://shop.example.auth0.com/"
SHOP_JWKS_URL = "https://shop.example.auth0.com/.well-known/jwks.json"
SHOP_DISCOVERY_URL = "https://shop.example.auth0.com/.well-known/openid-configuration"
SHOP_PATH = "/shop/mcp"
SHOP_RESOURCE = f"{BASE_URL}{SHOP_PATH}"
SHOP_METADATA_PATH = f"/.well-known/oauth-protected-resource{SHOP_PATH}"
SHOP_METADATA_URL = f"{BASE_URL}{SHOP_METADATA_PATH}"
SHOP_CHALLENGE = f'Bearer resource_metadata="{SHOP_METADATA_URL}"'


@dataclass(frozen=True)
class Site:
    """What differs between the default mount and the extra ``shop`` mount."""

    issuer: str
    jwks_url: str
    discovery_url: str
    resource: str
    metadata_url: str
    challenge: str


DEFAULT_SITE = Site(ISSUER, JWKS_URL, DISCOVERY_URL, RESOURCE, METADATA_URL, CHALLENGE)
SHOP_SITE = Site(
    SHOP_ISSUER,
    SHOP_JWKS_URL,
    SHOP_DISCOVERY_URL,
    SHOP_RESOURCE,
    SHOP_METADATA_URL,
    SHOP_CHALLENGE,
)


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
def make_rsa_jwk() -> dict[str, Any]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(RSAAlgorithm.to_jwk(key.public_key()))
    jwk.update({"kid": "rsa-key-1", "use": "sig", "alg": "RS256"})
    return jwk


def make_ec_jwk() -> dict[str, Any]:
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


def healthy_idp(*, site: Site = DEFAULT_SITE, **document_overrides: Any) -> World:
    """The IdP of ``site``; ``document_overrides`` change its discovery document."""
    world = World()
    document_overrides = {
        "issuer": site.issuer,
        "jwks_uri": site.jwks_url,
        **document_overrides,
    }
    world.add("GET", site.discovery_url, json=discovery_document(**document_overrides))
    world.add("GET", site.jwks_url, json={"keys": [make_rsa_jwk()]})
    return world


def healthy_server(
    fallback: Callable[[httpx.Request], httpx.Response] = blocked,
    *,
    site: Site = DEFAULT_SITE,
) -> World:
    """The public host: an exact forwarder in front of a healthy server."""
    world = World(fallback=fallback)
    world.add(
        "GET",
        site.metadata_url,
        json={
            "resource": site.resource,
            "authorization_servers": [site.issuer],
            "bearer_methods_supported": ["header"],
        },
    )
    world.add("POST", site.resource, status=401, headers={"www-authenticate": site.challenge})
    return world


def make_config(
    *mounts: McpMount,
    external_auth: McpExternalAuthConfig | None | str = "default",
    exec_env: str = "dev",
    allow_in_production: bool = False,
    resource: str = RESOURCE,
    docs_url: str | None = "/docs",
    redoc_url: str | None = "/redoc",
    openapi_url: str | None = "/openapi.json",
) -> SimpleNamespace:
    """The app config; ``mounts`` are the extra mounts of ``config.ai.mounts``."""
    if external_auth == "default":
        external_auth = McpExternalAuthConfig(
            issuer=ISSUER,
            jwks_url=JWKS_URL,
            resource=resource,
            allowed_subjects=["auth0|operator"],
        )
    config = SimpleNamespace(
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
    config.ai.mounts = list(mounts)
    return config


def run(
    config,
    idp: World,
    *,
    probe: World | None = None,
    base_url: str | None = None,
    local: World | None = None,
    local_url: str | None = None,
    mount: str | None = None,
):
    # Imported here: the doctor pulls in the MCP HTTP wiring (mcp extra).
    from fast_domain.ai.ops.doctor import run_ai_doctor

    probe = probe if probe is not None else World()
    local = local if local is not None else World(fallback=server_answer)
    with (
        httpx.Client(transport=httpx.MockTransport(idp.handler)) as idp_client,
        httpx.Client(transport=httpx.MockTransport(probe.handler)) as probe_client,
        httpx.Client(transport=httpx.MockTransport(local.handler)) as local_client,
    ):
        return run_ai_doctor(
            config,
            mount=mount,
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


def exposure(diagnostics):
    return one(diagnostics, "exposure")


def full_run(
    idp: World | None = None,
    probe: World | None = None,
    *,
    config: SimpleNamespace | None = None,
    base_url: str = BASE_URL,
    site: Site = DEFAULT_SITE,
    **kwargs,
):
    """A run against the healthy IdP and server of ``site`` unless given others."""
    idp = idp if idp is not None else healthy_idp(site=site)
    probe = probe if probe is not None else healthy_server(site=site)
    config = config if config is not None else make_config()
    return run(config, idp, probe=probe, base_url=base_url, **kwargs)


def render(diagnostics) -> str:
    return "\n".join(format_diagnostic_lines(diagnostics))
