"""Read-only diagnostics for the MCP mount with an external IdP (``ai.doctor``).

Checks the configured ``config.ai.external_auth`` bundle, the IdP metadata that
ChatGPT depends on, and (with a base URL) the server's own metadata and
challenge routes. It never reads or prints a token or key material. Values that
come from a remote document are printed with ``repr``, cut to a fixed length.

The only requests it makes:

- the IdP discovery document (up to two URLs) and the JWKS at ``jwks_url``,
  through the ``auth`` egress profile;
- with ``base_url``: ``GET`` of the protected resource metadata route and an
  anonymous ``POST`` of the MCP path (plus its slash-redirect target), through a
  plain client that is not profile-routed.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

import httpx
from jwt import PyJWTError
from jwt.algorithms import RSAAlgorithm

from fast_domain.ai.api.protected_resource import metadata_path, metadata_url
from fast_domain.ai.config import McpExternalAuthConfig
from fast_domain.auth.ops.doctor import Diagnostic
from fast_domain.egress.config import EGRESS_PROFILE_AUTH
from fast_domain.egress.httpx_client import build_routed_httpx_client

IDP_TIMEOUT_SECONDS = 10.0
PROBE_TIMEOUT_SECONDS = 5.0
MAX_SHOWN_LENGTH = 200

CHATGPT_STABLE_REDIRECT_URI = "https://chatgpt.com/connector_platform_oauth_redirect"
CHATGPT_STABLE_CLIENT_ID = "https://chatgpt.com/oauth/client.json"
OPENAI_DOCS_READ_ON = "2026-11-21"

_SKIPPED = "idp and base-url checks skipped"


def run_ai_doctor(
    config: Any,
    *,
    base_url: str | None = None,
    idp_client: httpx.Client | None = None,
    probe_client: httpx.Client | None = None,
) -> list[Diagnostic]:
    """Diagnose ``config.ai.external_auth`` and the IdP it points at.

    ``idp_client`` and ``probe_client`` replace the default clients (tests); the
    caller owns and closes them.
    """
    diagnostics: list[Diagnostic] = []
    external_auth = config.ai.external_auth

    usable = _check_external_auth(diagnostics, config, external_auth)
    _check_production_opt_in(diagnostics, config)
    if not usable:
        _add(diagnostics, "warn", "idp", f"{_SKIPPED}: external_auth is missing or invalid")
        return diagnostics

    with _client(idp_client, _build_idp_client) as client:
        _check_idp(diagnostics, external_auth, client)

    if base_url:
        with _client(probe_client, _build_probe_client) as client:
            _check_base_url(diagnostics, external_auth, base_url, client)
    return diagnostics


def _build_idp_client() -> httpx.Client:
    return build_routed_httpx_client(
        profile=EGRESS_PROFILE_AUTH,
        timeout=IDP_TIMEOUT_SECONDS,
        follow_redirects=False,
    )


def _build_probe_client() -> httpx.Client:
    return httpx.Client(timeout=PROBE_TIMEOUT_SECONDS, follow_redirects=False)


def _client(injected: httpx.Client | None, build: Callable[[], httpx.Client]):
    """Context manager that closes a client built here, never an injected one."""
    if injected is not None:
        return contextlib.nullcontext(injected)
    return build()


def _add(diagnostics: list[Diagnostic], level: str, name: str, message: str) -> None:
    diagnostics.append(Diagnostic(level=level, name=name, message=message))


def _shown(value: Any) -> str:
    """``repr`` of a value from a remote document, cut to ``MAX_SHOWN_LENGTH``."""
    text = repr(value)
    if len(text) <= MAX_SHOWN_LENGTH:
        return text
    return text[: MAX_SHOWN_LENGTH - 3] + "..."


# --- configuration -------------------------------------------------------------


def _check_external_auth(
    diagnostics: list[Diagnostic],
    config: Any,
    external_auth: McpExternalAuthConfig | None,
) -> bool:
    """Report the bundle. Return whether it is present and valid."""
    if external_auth is None:
        _add(
            diagnostics,
            "fail",
            "external_auth present",
            "config.ai.external_auth is not set; set the "
            "FAST_DOMAIN_AI_EXTERNAL_AUTH_* variables or the downstream hook",
        )
        return False
    _add(diagnostics, "ok", "external_auth present", "config.ai.external_auth is set")

    problems = external_auth.validate(
        auth_issuer=config.auth.access_token_issuer,
        allow_http_loopback=not config.auth.is_production_env(config.exec_env),
    )
    if not problems:
        _add(diagnostics, "ok", "external_auth config", "external_auth config is valid")
        return True
    for problem in problems:
        _add(diagnostics, "fail", "external_auth config", problem)
    return False


def _check_production_opt_in(diagnostics: list[Diagnostic], config: Any) -> None:
    if not config.auth.is_production_env(config.exec_env):
        _add(diagnostics, "ok", "production opt-in", "exec_env is not production")
    elif config.ai.allow_in_production:
        _add(diagnostics, "ok", "production opt-in", "config.ai.allow_in_production is set")
    else:
        _add(
            diagnostics,
            "warn",
            "production opt-in",
            "exec_env is production and config.ai.allow_in_production is false; "
            "the production security check fails the MCP mount",
        )


# --- IdP -----------------------------------------------------------------------


def _get_json_object(client: httpx.Client, url: str) -> tuple[dict | None, str]:
    """GET ``url`` and return ``(document, note)``; ``document`` is ``None`` on failure."""
    try:
        response = client.get(url)
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        return None, type(exc).__name__
    if response.status_code != 200:
        return None, f"HTTP {response.status_code}"
    try:
        payload = response.json()
    except ValueError:
        return None, "not JSON"
    if not isinstance(payload, dict):
        return None, "not a JSON object"
    return payload, "ok"


def _discovery_urls(issuer: str) -> list[str]:
    """OpenID Connect discovery URL, then the RFC 8414 form."""
    parts = urlsplit(issuer)
    path = parts.path.rstrip("/")
    origin = f"{parts.scheme}://{parts.netloc}"
    return [
        f"{origin}{path}/.well-known/openid-configuration",
        f"{origin}/.well-known/oauth-authorization-server{path}",
    ]


def _check_idp(
    diagnostics: list[Diagnostic],
    external_auth: McpExternalAuthConfig,
    client: httpx.Client,
) -> None:
    document = _check_discovery(diagnostics, external_auth, client)
    if document is not None:
        _check_issuer(diagnostics, external_auth, document)
        _check_jwks_uri(diagnostics, external_auth, document)
        _check_pkce(diagnostics, document)
        _check_endpoints(diagnostics, document)
        _check_iss_parameter(diagnostics, document)
        _check_client_registration(diagnostics, document)
        _check_offline_access(diagnostics, document)
    _check_jwks(diagnostics, external_auth, client)


def _check_discovery(
    diagnostics: list[Diagnostic],
    external_auth: McpExternalAuthConfig,
    client: httpx.Client,
) -> dict | None:
    attempts: list[str] = []
    for url in _discovery_urls(external_auth.issuer):
        document, note = _get_json_object(client, url)
        if document is not None:
            _add(diagnostics, "ok", "idp discovery", f"loaded {url}")
            return document
        attempts.append(f"{url} ({note})")
    _add(
        diagnostics,
        "fail",
        "idp discovery",
        "no discovery document loaded: " + "; ".join(attempts),
    )
    return None


def _check_issuer(
    diagnostics: list[Diagnostic],
    external_auth: McpExternalAuthConfig,
    document: dict,
) -> None:
    advertised = document.get("issuer")
    if advertised == external_auth.issuer:
        _add(diagnostics, "ok", "idp issuer", "document issuer equals the configured issuer")
        return
    _add(
        diagnostics,
        "fail",
        "idp issuer",
        f"document issuer is {_shown(advertised)} but the configured issuer is "
        f"{_shown(external_auth.issuer)}; the issuer is compared as an exact string",
    )


def _check_jwks_uri(
    diagnostics: list[Diagnostic],
    external_auth: McpExternalAuthConfig,
    document: dict,
) -> None:
    advertised = document.get("jwks_uri")
    if advertised == external_auth.jwks_url:
        _add(diagnostics, "ok", "idp jwks_uri", "document jwks_uri equals the configured jwks_url")
        return
    _add(
        diagnostics,
        "warn",
        "idp jwks_uri",
        f"document jwks_uri is {_shown(advertised)} but the configured jwks_url is "
        f"{_shown(external_auth.jwks_url)}",
    )


def _check_pkce(diagnostics: list[Diagnostic], document: dict) -> None:
    methods = document.get("code_challenge_methods_supported")
    if isinstance(methods, list) and "S256" in methods:
        _add(diagnostics, "ok", "idp pkce", "code_challenge_methods_supported includes S256")
        return
    _add(
        diagnostics,
        "fail",
        "idp pkce",
        "code_challenge_methods_supported lacks S256 (ChatGPT refuses the "
        f"server): {_shown(methods)}",
    )


def _is_https_url(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    return parts.scheme == "https" and bool(parts.hostname)


def _check_endpoints(diagnostics: list[Diagnostic], document: dict) -> None:
    bad = [
        f"{name}={_shown(document.get(name))}"
        for name in ("authorization_endpoint", "token_endpoint")
        if not _is_https_url(document.get(name))
    ]
    if not bad:
        _add(
            diagnostics,
            "ok",
            "idp endpoints",
            "authorization_endpoint and token_endpoint are https URLs",
        )
        return
    _add(
        diagnostics,
        "fail",
        "idp endpoints",
        "authorization_endpoint and token_endpoint must be present https URLs: "
        + ", ".join(bad),
    )


def _check_iss_parameter(diagnostics: list[Diagnostic], document: dict) -> None:
    supported = document.get("authorization_response_iss_parameter_supported") is True
    if supported:
        detail = (
            "authorization_response_iss_parameter_supported is true; ChatGPT then "
            f"uses the stable redirect URI {CHATGPT_STABLE_REDIRECT_URI} and the "
            f"CIMD client id {CHATGPT_STABLE_CLIENT_ID}"
        )
    else:
        detail = (
            "authorization_response_iss_parameter_supported is not true; ChatGPT "
            "then uses a per-callback redirect URI and CIMD client id (copy them "
            "from the ChatGPT plugin page)"
        )
    _add(
        diagnostics,
        "hint",
        "idp iss parameter",
        f"{detail}. This follows the OpenAI documentation read on "
        f"{OPENAI_DOCS_READ_ON}; it was not tested.",
    )


def _check_client_registration(diagnostics: list[Diagnostic], document: dict) -> None:
    options: list[str] = []
    if document.get("client_id_metadata_document_supported") is True:
        options.append("CIMD")
    registration_endpoint = document.get("registration_endpoint")
    if isinstance(registration_endpoint, str) and registration_endpoint:
        options.append(f"DCR (registration_endpoint {_shown(registration_endpoint)})")
    _add(
        diagnostics,
        "hint",
        "idp client registration",
        ", ".join(options) if options else "predefined client only",
    )


def _check_offline_access(diagnostics: list[Diagnostic], document: dict) -> None:
    scopes = document.get("scopes_supported")
    if isinstance(scopes, list) and "offline_access" in scopes:
        _add(diagnostics, "ok", "idp offline_access", "scopes_supported includes offline_access")
        return
    _add(
        diagnostics,
        "warn",
        "idp offline_access",
        "scopes_supported is missing or lacks offline_access (refresh may be unavailable)",
    )


def _usable_rsa_key_count(keys: list) -> int:
    """Number of RSA keys with a ``kid`` that PyJWT can load (the guard's rule)."""
    count = 0
    for jwk in keys:
        if not isinstance(jwk, dict) or jwk.get("kty") != "RSA":
            continue
        kid = jwk.get("kid")
        if not isinstance(kid, str) or not kid:
            continue
        try:
            RSAAlgorithm.from_jwk(jwk)
        except (PyJWTError, KeyError, TypeError, ValueError):
            continue
        count += 1
    return count


def _check_jwks(
    diagnostics: list[Diagnostic],
    external_auth: McpExternalAuthConfig,
    client: httpx.Client,
) -> None:
    document, note = _get_json_object(client, external_auth.jwks_url)
    if document is None:
        _add(
            diagnostics,
            "fail",
            "idp jwks",
            f"the key set at jwks_url did not load ({note})",
        )
        return
    keys = document.get("keys")
    if not isinstance(keys, list):
        _add(diagnostics, "fail", "idp jwks", "the key set has no keys list")
        return
    count = _usable_rsa_key_count(keys)
    if count == 0:
        _add(
            diagnostics,
            "fail",
            "idp jwks",
            f"the key set has no RSA key with a kid ({len(keys)} entries)",
        )
        return
    _add(
        diagnostics,
        "ok",
        "idp jwks",
        f"the key set has {count} RSA key(s) with a kid ({len(keys)} entries)",
    )


# --- this server (--base-url) ----------------------------------------------------


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}".lower()


def _check_base_url(
    diagnostics: list[Diagnostic],
    external_auth: McpExternalAuthConfig,
    base_url: str,
    client: httpx.Client,
) -> None:
    try:
        parts = urlsplit(base_url)
        valid = parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        valid = False
    if not valid:
        _add(
            diagnostics,
            "fail",
            "base-url",
            f"--base-url must be an absolute http(s) URL, got {_shown(base_url)}",
        )
        return
    base = base_url.rstrip("/")
    _check_metadata_route(diagnostics, external_auth, base, client)
    _check_challenge(diagnostics, external_auth, base, client)
    _check_base_url_origin(diagnostics, external_auth, base)


def _check_metadata_route(
    diagnostics: list[Diagnostic],
    external_auth: McpExternalAuthConfig,
    base: str,
    client: httpx.Client,
) -> None:
    url = f"{base}{metadata_path(external_auth)}"
    document, note = _get_json_object(client, url)
    if document is None:
        _add(diagnostics, "fail", "metadata route", f"GET {url} failed ({note})")
        return
    problems = []
    if document.get("resource") != external_auth.resource:
        problems.append(
            f"resource is {_shown(document.get('resource'))}, "
            f"expected {_shown(external_auth.resource)}"
        )
    if document.get("authorization_servers") != [external_auth.issuer]:
        problems.append(
            f"authorization_servers is {_shown(document.get('authorization_servers'))}, "
            f"expected {_shown([external_auth.issuer])}"
        )
    if problems:
        _add(diagnostics, "fail", "metadata route", f"GET {url}: " + "; ".join(problems))
        return
    _add(
        diagnostics,
        "ok",
        "metadata route",
        f"GET {url} returned the expected resource and authorization_servers",
    )


def _is_slash_redirect(response: httpx.Response, path: str) -> bool:
    """Whether ``response`` redirects ``path`` to ``path`` plus a trailing slash.

    A forwarder, or a server older than the exact-path route, answers a request
    for the mount path without the trailing slash with a redirect. Only that one
    hop is followed, and always against the probed origin, so the probe never
    leaves the base URL.
    """
    if response.status_code not in (307, 308) or path.endswith("/"):
        return False
    location = response.headers.get("location", "")
    try:
        return urlsplit(location).path == f"{path}/"
    except ValueError:
        return False


def _check_challenge(
    diagnostics: list[Diagnostic],
    external_auth: McpExternalAuthConfig,
    base: str,
    client: httpx.Client,
) -> None:
    path = urlsplit(external_auth.resource).path
    url = f"{base}{path}"
    expected = f'resource_metadata="{metadata_url(external_auth)}"'
    redirected = False
    try:
        response = client.post(url)
        if _is_slash_redirect(response, path):
            redirected = True
            url = f"{url}/"
            response = client.post(url)
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        _add(
            diagnostics,
            "fail",
            "challenge",
            f"anonymous POST {url} failed ({type(exc).__name__})",
        )
        return

    header = response.headers.get("www-authenticate", "")
    if response.status_code == 401 and expected in header:
        if redirected:
            _add(
                diagnostics,
                "warn",
                "challenge",
                f"anonymous POST {base}{path} was redirected to {path}/, where "
                f"{url} returned 401 with the expected resource_metadata; the "
                "app answers the exact path without a redirect, so the redirect "
                "comes from a forwarder or an older server version, and a "
                "client that does not follow redirects would fail",
            )
            return
        _add(
            diagnostics,
            "ok",
            "challenge",
            f"anonymous POST {url} returned 401 with the expected resource_metadata",
        )
        return
    _add(
        diagnostics,
        "fail",
        "challenge",
        f"anonymous POST {url} returned HTTP {response.status_code} with "
        f"WWW-Authenticate {_shown(header)}; expected 401 containing {expected}",
    )


def _check_base_url_origin(
    diagnostics: list[Diagnostic],
    external_auth: McpExternalAuthConfig,
    base: str,
) -> None:
    resource_origin = _origin(external_auth.resource)
    base_origin = _origin(base)
    if base_origin == resource_origin:
        _add(diagnostics, "ok", "base-url origin", "--base-url has the origin of resource")
        return
    _add(
        diagnostics,
        "warn",
        "base-url origin",
        f"--base-url origin {base_origin} differs from the resource origin "
        f"{resource_origin}; the probe proves the app but not the public route",
    )
