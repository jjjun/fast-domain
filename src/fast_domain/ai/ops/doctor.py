"""Read-only diagnostics for the MCP mount with an external IdP (``ai.doctor``).

Checks the configured ``config.ai.external_auth`` bundle, the IdP metadata that
ChatGPT depends on, and (with a base URL) the server's own metadata and
challenge routes and whether the public host forwards more than the public
paths. It never reads or prints a token or key material. Values that come from
a remote document are printed with ``repr``, cut to a fixed length. It prints
the paths and status codes of the exposure probes, never a response body or a
header value.

With ``mount`` it runs the same checks against one extra mount of
``config.ai.mounts`` (its ``external_auth`` and its path) instead of the default
mount. ``mount_problems`` of the whole configuration is reported on every run
that checks a mount.

The only requests it makes:

- the IdP discovery document (up to two URLs) and the JWKS at ``jwks_url``,
  through the ``auth`` egress profile;
- with ``base_url``: ``GET`` of the protected resource metadata route and an
  anonymous ``POST`` of the MCP path (plus its slash-redirect target), through a
  plain client that is not profile-routed;
- with ``base_url`` (when the exposure check runs): anonymous ``GET`` probes of
  paths that are not public, through the same plain client, each compared with
  the answer of the server itself at ``local_url`` (default
  ``http://127.0.0.1:<server_port>``), through a plain client with
  ``trust_env=False``. Redirects are never followed.
"""

from __future__ import annotations

import contextlib
import secrets
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

import httpx
from jwt import PyJWTError
from jwt.algorithms import RSAAlgorithm

from fast_domain.ai.api.mounts import _is_valid_path, mount_problems
from fast_domain.ai.api.protected_resource import (
    metadata_path,
    metadata_url,
    public_paths,
)
from fast_domain.ai.config import McpExternalAuthConfig, McpMount, _is_loopback_host
from fast_domain.ai.principal import DEFAULT_MOUNT_NAME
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
    mount: str | None = None,
    base_url: str | None = None,
    idp_client: httpx.Client | None = None,
    probe_client: httpx.Client | None = None,
    local_url: str | None = None,
    local_client: httpx.Client | None = None,
) -> list[Diagnostic]:
    """Diagnose ``config.ai.external_auth`` and the IdP it points at.

    ``mount`` is the name of an extra mount in ``config.ai.mounts``: its
    ``external_auth`` and path are diagnosed instead. ``None`` and ``default``
    mean the default mount. ``local_url`` is the URL of the server itself for
    the exposure check (default ``http://127.0.0.1:<config.server_port>``).
    ``idp_client``, ``probe_client`` and ``local_client`` replace the default
    clients (tests); the caller owns and closes them.
    """
    diagnostics: list[Diagnostic] = []
    extra = None
    if mount is not None and mount != DEFAULT_MOUNT_NAME:
        extra = _find_mount(config, mount)
        if extra is None:
            _add(
                diagnostics,
                "fail",
                "mount",
                f"unknown mount {_shown(mount)}; configured mounts: "
                + ", ".join([DEFAULT_MOUNT_NAME, *_mount_names(config)]),
            )
            return diagnostics
    external_auth = config.ai.external_auth if extra is None else extra.external_auth

    _check_mounts(diagnostics, config, extra)
    usable = _check_external_auth(diagnostics, config, external_auth, extra)
    if extra is not None:
        _check_admin_tokens(diagnostics, extra)
    _check_production_opt_in(diagnostics, config)
    if not usable:
        _add(diagnostics, "warn", "idp", f"{_SKIPPED}: external_auth is missing or invalid")
        return diagnostics

    mcp_path = _mcp_path(external_auth, extra)
    public_list = _public_path_list(config, external_auth, mcp_path)
    _check_public_paths(diagnostics, public_list)

    with _client(idp_client, _build_idp_client) as client:
        _check_idp(diagnostics, external_auth, client)

    if base_url:
        with (
            _client(probe_client, _build_probe_client) as client,
            _client(local_client, _build_local_client) as local,
        ):
            _check_base_url(
                diagnostics,
                config,
                external_auth,
                base_url,
                client,
                local,
                local_url,
                mcp_path,
                public_list,
            )
    return diagnostics


def _build_idp_client() -> httpx.Client:
    return build_routed_httpx_client(
        profile=EGRESS_PROFILE_AUTH,
        timeout=IDP_TIMEOUT_SECONDS,
        follow_redirects=False,
    )


def _build_probe_client() -> httpx.Client:
    return httpx.Client(timeout=PROBE_TIMEOUT_SECONDS, follow_redirects=False)


def _build_local_client() -> httpx.Client:
    # trust_env=False: a loopback request must not go through an ambient proxy.
    return httpx.Client(
        timeout=PROBE_TIMEOUT_SECONDS, follow_redirects=False, trust_env=False
    )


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


def _find_mount(config: Any, name: str) -> McpMount | None:
    for mount in config.ai.mounts:
        if isinstance(mount, McpMount) and mount.name == name:
            return mount
    return None


def _mount_names(config: Any) -> list[str]:
    return [
        mount.name
        for mount in config.ai.mounts
        if isinstance(mount, McpMount) and isinstance(mount.name, str) and mount.name
    ]


def _check_mounts(
    diagnostics: list[Diagnostic], config: Any, extra: McpMount | None
) -> None:
    """Name the mount this run checks, then report ``mount_problems`` of the config."""
    mounts = config.ai.mounts
    if extra is not None:
        _add(
            diagnostics,
            "hint",
            "mount",
            f"checking the extra mount {extra.name!r} (path {extra.path!r}); no "
            "other mount is checked in this run",
        )
    elif _mount_names(config):
        _add(
            diagnostics,
            "hint",
            "mount",
            "checking the default mount; extra mounts not checked: "
            + ", ".join(_mount_names(config))
            + "; run with --mount NAME to check one",
        )
    if not mounts:
        return
    problems = mount_problems(config)
    if not problems:
        _add(diagnostics, "ok", "mount config", "config.ai.mounts is valid")
        return
    for problem in problems:
        _add(diagnostics, "fail", "mount config", problem)


def _check_admin_tokens(diagnostics: list[Diagnostic], mount: McpMount) -> None:
    accepted = mount.accept_admin_tokens
    if accepted is True:
        detail = "fast-domain admin tokens are accepted next to external tokens"
    elif accepted is False:
        detail = "fast-domain admin tokens are refused; only external tokens are accepted"
    else:
        detail = f"{accepted!r} is not a bool"
    _add(
        diagnostics,
        "hint",
        "accept_admin_tokens",
        f"mount {mount.name!r} accept_admin_tokens: {detail}",
    )


def _check_external_auth(
    diagnostics: list[Diagnostic],
    config: Any,
    external_auth: McpExternalAuthConfig | None,
    mount: McpMount | None = None,
) -> bool:
    """Report the bundle. Return whether it is present and valid.

    ``mount`` is the extra mount whose bundle this is, ``None`` for the default
    mount. An extra mount may go without a bundle (admin tokens only).
    """
    where = (
        "config.ai.external_auth"
        if mount is None
        else f"mount {mount.name!r} external_auth"
    )
    if external_auth is None:
        if mount is not None:
            _add(
                diagnostics,
                "warn",
                "external_auth present",
                f"{where} is not set; the mount accepts fast-domain admin tokens only",
            )
            return False
        _add(
            diagnostics,
            "fail",
            "external_auth present",
            "config.ai.external_auth is not set; set the "
            "FAST_DOMAIN_AI_EXTERNAL_AUTH_* variables or the downstream hook",
        )
        return False
    _add(diagnostics, "ok", "external_auth present", f"{where} is set")
    if not isinstance(external_auth, McpExternalAuthConfig):
        _add(
            diagnostics,
            "fail",
            "external_auth config",
            f"{where} must be a McpExternalAuthConfig",
        )
        return False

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


def _mcp_path(external_auth: McpExternalAuthConfig, mount: McpMount | None) -> str:
    """MCP path of a mount: its own ``path``, or the path of ``resource`` (default mount)."""
    if mount is not None and _is_valid_path(mount.path):
        return mount.path.rstrip("/")
    return public_paths(external_auth)[0]


def _public_path_list(
    config: Any, external_auth: McpExternalAuthConfig, mcp_path: str
) -> list[str]:
    """Paths a forwarder in front of the checked mount may pass.

    The MCP path and the metadata path of the checked mount come first, then
    those of every other mount (the default mount included) whose ``resource``
    has the same origin: one forwarder in front of that origin serves them all.
    """
    origin = _origin(external_auth.resource)
    paths = [mcp_path, metadata_path(external_auth)]
    candidates = [(config.ai.external_auth, None)]
    candidates += [
        (mount.external_auth, mount)
        for mount in config.ai.mounts
        if isinstance(mount, McpMount)
    ]
    for other_auth, other_mount in candidates:
        if other_auth is external_auth or not isinstance(
            other_auth, McpExternalAuthConfig
        ):
            continue
        if not isinstance(other_auth.resource, str):
            continue
        try:
            other_origin = _origin(other_auth.resource)
        except ValueError:
            continue
        other_path = _mcp_path(other_auth, other_mount)
        if other_origin == origin and other_path.strip("/"):
            paths += [other_path, metadata_path(other_auth)]
    return list(dict.fromkeys(paths))


def _join_paths(paths: list[str]) -> str:
    """``a and b``, or ``a, b and c`` for more paths."""
    return f"{', '.join(paths[:-1])} and {paths[-1]}"


def _check_public_paths(diagnostics: list[Diagnostic], public_list: list[str]) -> None:
    _add(
        diagnostics,
        "hint",
        "public paths",
        f"a forwarder in front of this server must pass exactly {_join_paths(public_list)}; "
        "no other path of the server needs to be public",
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
    config: Any,
    external_auth: McpExternalAuthConfig,
    base_url: str,
    client: httpx.Client,
    local_client: httpx.Client,
    local_url: str | None,
    mcp_path: str,
    public_list: list[str],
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
    _check_challenge(diagnostics, external_auth, base, client, mcp_path)
    _check_base_url_origin(diagnostics, external_auth, base)
    _check_exposure(
        diagnostics,
        config,
        external_auth,
        base,
        client,
        local_client,
        local_url,
        mcp_path,
        public_list,
    )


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
    path: str,
) -> None:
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


# --- exposure (--base-url) ---------------------------------------------------------


def _is_http_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        return False


def _get_anonymous(client: httpx.Client, url: str) -> httpx.Response:
    """GET ``url`` without credentials; a cookie set by an earlier probe is dropped."""
    client.cookies.clear()
    return client.get(url, follow_redirects=False)


def _exposure_probes(
    config: Any, mcp_path: str, nonce: str
) -> tuple[list[str], list[str]]:
    """Return ``(other, near_misses)``: the paths to probe, none of them public.

    ``other`` are paths a forwarder must not pass. ``near_misses`` are paths a
    rule that is a prefix or a suffix match of the MCP path (of the mount being
    checked) would pass. Paths under a mount are not probed: the same guard
    serves them.
    """
    name = f"ai-doctor-probe-{nonce}"
    other = [f"/{name}"]
    segments = [segment for segment in mcp_path.split("/") if segment]
    if len(segments) > 1:
        other.append("/" + "/".join([*segments[:-1], name]))
    other += [
        url
        for url in (config.openapi_url, config.docs_url, config.redoc_url)
        if url
    ]
    near_misses = [f"{mcp_path}-{name}", f"/{name}{mcp_path}"]
    return other, near_misses


def _check_exposure(
    diagnostics: list[Diagnostic],
    config: Any,
    external_auth: McpExternalAuthConfig,
    base: str,
    client: httpx.Client,
    local_client: httpx.Client,
    local_url: str | None,
    mcp_path: str,
    public_list: list[str],
) -> None:
    """Check that the public host forwards the public paths and nothing else.

    A probe is forwarded when the public host answers it with the status and the
    bytes the server itself answers at ``local_url``. The error bodies of the
    server are static, so an unknown path answers the same bytes locally and
    through a forwarder that passes it.
    """
    if local_url is None:
        local_url = f"http://127.0.0.1:{config.server_port or '8110'}"
    if not _is_http_url(local_url):
        _add(
            diagnostics,
            "fail",
            "local-url",
            f"--local-url must be an absolute http(s) URL, got {_shown(local_url)}",
        )
        return
    local_base = local_url.rstrip("/")

    base_origin = _origin(base)
    resource_origin = _origin(external_auth.resource)
    if base_origin != resource_origin:
        _add(
            diagnostics,
            "hint",
            "exposure",
            f"not checked: --base-url origin {base_origin} differs from the "
            f"resource origin {resource_origin}, so it is not the public host",
        )
        return
    if _is_loopback_host(urlsplit(base).hostname) or base_origin == _origin(local_base):
        _add(
            diagnostics,
            "hint",
            "exposure",
            f"not checked: --base-url {base_origin} is the server itself, not a "
            "forwarder in front of it; pass the public base URL to check exposure",
        )
        return

    other, near_misses = _exposure_probes(config, mcp_path, secrets.token_hex(8))
    local_responses: dict[str, httpx.Response] = {}
    for path in other + near_misses:
        try:
            local_responses[path] = _get_anonymous(local_client, f"{local_base}{path}")
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            _add(
                diagnostics,
                "warn",
                "exposure",
                f"not checked: the server is not reachable at {local_base} "
                f"(GET {path} failed: {type(exc).__name__}); run the doctor on "
                "the server host or pass --local-url",
            )
            return

    usable = 0
    forwarded_other: list[str] = []
    forwarded_near: list[str] = []
    for path in other + near_misses:
        local = local_responses[path]
        if not local.content:
            continue
        usable += 1
        try:
            public = _get_anonymous(client, f"{base}{path}")
        except (httpx.HTTPError, httpx.InvalidURL):
            continue
        if public.status_code == local.status_code and public.content == local.content:
            shown = f"{path} (HTTP {public.status_code})"
            (forwarded_other if path in other else forwarded_near).append(shown)

    forwarded = ", ".join(forwarded_other + forwarded_near)
    if forwarded_other:
        _add(
            diagnostics,
            "fail",
            "exposure",
            f"{base} forwards more than the public paths; anonymous GET "
            f"returned the response of the server for: {forwarded}; restrict "
            f"the forwarder to exactly {_join_paths(public_list)}",
        )
    elif forwarded_near:
        _add(
            diagnostics,
            "warn",
            "exposure",
            f"the forwarder rule matches more than the exact MCP path {mcp_path} "
            f"(a prefix or a suffix): {forwarded}; anchor the rule to exactly "
            f"{_join_paths(public_list)}",
        )
    elif usable:
        _add(
            diagnostics,
            "ok",
            "exposure",
            f"{usable} other path(s) probed through {base} without getting the "
            "response of the server",
        )
    else:
        _add(
            diagnostics,
            "warn",
            "exposure",
            "not checked: the server answered every probe with an empty body",
        )
