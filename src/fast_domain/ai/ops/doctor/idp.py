"""The IdP checks of ``ai.doctor``: discovery document and JWKS."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import httpx
from jwt import PyJWTError
from jwt.algorithms import RSAAlgorithm

from fast_domain.ai.api.guard_log import loggable
from fast_domain.ai.ops.doctor.common import DoctorRun, get_json_object

CHATGPT_STABLE_REDIRECT_URI = "https://chatgpt.com/connector_platform_oauth_redirect"
CHATGPT_STABLE_CLIENT_ID = "https://chatgpt.com/oauth/client.json"
OPENAI_DOCS_READ_ON = "2026-11-21"


def _discovery_urls(issuer: str) -> list[str]:
    """OpenID Connect discovery URL, then the RFC 8414 form."""
    parts = urlsplit(issuer)
    path = parts.path.rstrip("/")
    origin = f"{parts.scheme}://{parts.netloc}"
    return [
        f"{origin}{path}/.well-known/openid-configuration",
        f"{origin}/.well-known/oauth-authorization-server{path}",
    ]


def check_idp(run: DoctorRun, client: httpx.Client) -> None:
    document = _check_discovery(run, client)
    if document is not None:
        _check_issuer(run, document)
        _check_jwks_uri(run, document)
        _check_pkce(run, document)
        _check_endpoints(run, document)
        _check_iss_parameter(run, document)
        _check_client_registration(run, document)
        _check_offline_access(run, document)
    _check_jwks(run, client)


def _check_discovery(run: DoctorRun, client: httpx.Client) -> dict | None:
    attempts: list[str] = []
    for url in _discovery_urls(run.external_auth.issuer):
        document, note = get_json_object(client, url)
        if document is not None:
            run.add("ok", "idp discovery", f"loaded {url}")
            return document
        attempts.append(f"{url} ({note})")
    run.add(
        "fail",
        "idp discovery",
        "no discovery document loaded: " + "; ".join(attempts),
    )
    return None


def _check_issuer(run: DoctorRun, document: dict) -> None:
    external_auth = run.external_auth
    advertised = document.get("issuer")
    if advertised == external_auth.issuer:
        run.add("ok", "idp issuer", "document issuer equals the configured issuer")
        return
    run.add(
        "fail",
        "idp issuer",
        f"document issuer is {loggable(advertised)} but the configured issuer is "
        f"{loggable(external_auth.issuer)}; the issuer is compared as an exact string",
    )


def _check_jwks_uri(run: DoctorRun, document: dict) -> None:
    external_auth = run.external_auth
    advertised = document.get("jwks_uri")
    if advertised == external_auth.jwks_url:
        run.add(
            "ok", "idp jwks_uri", "document jwks_uri equals the configured jwks_url"
        )
        return
    run.add(
        "warn",
        "idp jwks_uri",
        f"document jwks_uri is {loggable(advertised)} but the configured jwks_url is "
        f"{loggable(external_auth.jwks_url)}",
    )


def _check_pkce(run: DoctorRun, document: dict) -> None:
    methods = document.get("code_challenge_methods_supported")
    if isinstance(methods, list) and "S256" in methods:
        run.add("ok", "idp pkce", "code_challenge_methods_supported includes S256")
        return
    run.add(
        "fail",
        "idp pkce",
        "code_challenge_methods_supported lacks S256 (ChatGPT refuses the "
        f"server): {loggable(methods)}",
    )


def _is_https_url(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    return parts.scheme == "https" and bool(parts.hostname)


def _check_endpoints(run: DoctorRun, document: dict) -> None:
    bad = [
        f"{name}={loggable(document.get(name))}"
        for name in ("authorization_endpoint", "token_endpoint")
        if not _is_https_url(document.get(name))
    ]
    if not bad:
        run.add(
            "ok",
            "idp endpoints",
            "authorization_endpoint and token_endpoint are https URLs",
        )
        return
    run.add(
        "fail",
        "idp endpoints",
        "authorization_endpoint and token_endpoint must be present https URLs: "
        + ", ".join(bad),
    )


def _check_iss_parameter(run: DoctorRun, document: dict) -> None:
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
    run.add(
        "hint",
        "idp iss parameter",
        f"{detail}. This follows the OpenAI documentation read on "
        f"{OPENAI_DOCS_READ_ON}; it was not tested.",
    )


def _check_client_registration(run: DoctorRun, document: dict) -> None:
    options: list[str] = []
    if document.get("client_id_metadata_document_supported") is True:
        options.append("CIMD")
    registration_endpoint = document.get("registration_endpoint")
    if isinstance(registration_endpoint, str) and registration_endpoint:
        options.append(f"DCR (registration_endpoint {loggable(registration_endpoint)})")
    run.add(
        "hint",
        "idp client registration",
        ", ".join(options) if options else "predefined client only",
    )


def _check_offline_access(run: DoctorRun, document: dict) -> None:
    scopes = document.get("scopes_supported")
    if isinstance(scopes, list) and "offline_access" in scopes:
        run.add("ok", "idp offline_access", "scopes_supported includes offline_access")
        return
    run.add(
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


def _check_jwks(run: DoctorRun, client: httpx.Client) -> None:
    document, note = get_json_object(client, run.external_auth.jwks_url)
    if document is None:
        run.add(
            "fail",
            "idp jwks",
            f"the key set at jwks_url did not load ({note})",
        )
        return
    keys = document.get("keys")
    if not isinstance(keys, list):
        run.add("fail", "idp jwks", "the key set has no keys list")
        return
    count = _usable_rsa_key_count(keys)
    if count == 0:
        run.add(
            "fail",
            "idp jwks",
            f"the key set has no RSA key with a kid ({len(keys)} entries)",
        )
        return
    run.add(
        "ok",
        "idp jwks",
        f"the key set has {count} RSA key(s) with a kid ({len(keys)} entries)",
    )
