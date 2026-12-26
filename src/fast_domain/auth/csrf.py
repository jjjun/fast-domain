"""CSRF token and origin validation for cookie-authenticated requests."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from urllib.parse import urlparse

from fastapi import HTTPException, Request

from fast_domain.auth._config import load_auth_runtime
from fast_domain.auth._signed_token import sign_claims, verify_claims

CSRF_HEADER_NAME = "X-CSRF-Token"


def _csrf_secret() -> bytes:
    auth_config = load_auth_runtime().auth
    secret = auth_config.secret_key or auth_config.private_key
    if not secret:
        raise RuntimeError("CSRF protection requires configured authentication key material")
    return secret.encode("utf-8")


def _cookie_fingerprint(cookie_token: str) -> str:
    return hashlib.sha256(cookie_token.encode("utf-8")).hexdigest()


def issue_csrf_token(cookie_token: str) -> str:
    """Issue a short-lived token bound to the current authentication cookie."""
    auth_config = load_auth_runtime().auth
    claims = {
        "cookie": _cookie_fingerprint(cookie_token),
        "expires": int(time.time()) + auth_config.csrf_token_ttl_seconds,
        "nonce": secrets.token_urlsafe(24),
    }
    return sign_claims(claims, _csrf_secret())


def validate_csrf_token(
    token: str | None,
    cookie_token: str,
    csrf_cookie_token: str | None,
) -> bool:
    """Validate a signed double-submit token for an auth cookie.

    A token that is not valid gives ``False``, whatever text it holds: a
    malformed token is rejected, it does not raise.

    What needs no key is decided first. A missing token, a token without a
    ``.``, a missing CSRF cookie, a token or CSRF cookie that is not ASCII,
    and a token that differs from the CSRF cookie give ``False`` before the
    key is read. Every other token reads the key (see ``_csrf_secret``),
    whether it is well formed or not. For those tokens an error of the
    configuration is raised: ``RuntimeError`` without key material, and
    ``UnicodeEncodeError`` for key material that cannot be encoded as UTF-8.
    """
    if not token or "." not in token:
        return False
    if csrf_cookie_token is None:
        return False
    # hmac.compare_digest refuses non-ASCII text, and an issued token is ASCII.
    if not (token.isascii() and csrf_cookie_token.isascii()):
        return False
    if not hmac.compare_digest(token, csrf_cookie_token):
        return False

    # Read before the token is decoded, so that an error of the configuration
    # does not depend on whether the token is well formed.
    secret = _csrf_secret()
    encoded_payload, encoded_signature = token.rsplit(".", 1)
    claims = verify_claims(encoded_payload, encoded_signature, lambda: secret)
    if claims is None:
        return False

    try:
        cookie_fingerprint = _cookie_fingerprint(cookie_token)
    except UnicodeEncodeError:
        # A lone surrogate cannot be hashed, so no token is issued for it.
        return False
    if claims.get("cookie") != cookie_fingerprint:
        return False
    expires = claims.get("expires")
    if not isinstance(expires, int) or expires < int(time.time()):
        return False

    return True


def request_origin(request: Request) -> str:
    """Return the request origin, honoring forwarded headers only when enabled."""
    auth_config = load_auth_runtime().auth
    if auth_config.csrf_trust_forwarded_origin:
        forwarded = request.headers.get("forwarded")
        if forwarded:
            values = {}
            for item in forwarded.split(",", 1)[0].split(";"):
                key, separator, value = item.partition("=")
                if separator:
                    values[key.strip().lower()] = value.strip().strip('"')
            if values.get("proto") and values.get("host"):
                return f"{values['proto']}://{values['host']}"
        proto = request.headers.get("x-forwarded-proto")
        host = request.headers.get("x-forwarded-host")
        if proto and host:
            return f"{proto.split(',', 1)[0].strip()}://{host.split(',', 1)[0].strip()}"
    return str(request.base_url).rstrip("/")


def _normalize_origin(value: str) -> str | None:
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return f"{parsed.scheme}://{parsed.netloc}"


def validate_request_origin(request: Request) -> bool:
    """Require Origin or Referer to match a configured trusted origin."""
    origin = request.headers.get("origin")
    if not origin:
        referer = request.headers.get("referer")
        origin = _normalize_origin(referer) if referer else None
    else:
        origin = _normalize_origin(origin)
    if origin is None:
        return False

    auth_config = load_auth_runtime().auth
    trusted_origins = {
        normalized
        for candidate in auth_config.csrf_trusted_origins
        if (normalized := _normalize_origin(candidate)) is not None
    }
    if not trusted_origins:
        trusted_origins.add(request_origin(request))
    return origin in trusted_origins


def validate_cookie_login_origin(request: Request) -> None:
    """Reject untrusted browser origins before a route establishes an auth cookie."""
    auth_config = load_auth_runtime().auth
    if not (auth_config.enable and auth_config.enable_cookie and auth_config.csrf_enabled):
        return

    has_browser_origin = (
        request.headers.get("origin") is not None
        or request.headers.get("referer") is not None
    )
    cross_site_fetch = request.headers.get("sec-fetch-site", "").lower() == "cross-site"
    if (has_browser_origin or cross_site_fetch) and not validate_request_origin(request):
        raise HTTPException(status_code=403, detail="CSRF origin validation failed")
