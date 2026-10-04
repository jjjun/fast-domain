"""Google Identity Services ID token verification."""

from __future__ import annotations

import asyncio
import hmac
import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx
import jwt

from fast_domain.auth.config import AuthConfig
from fast_domain.egress.config import EGRESS_PROFILE_AUTH
from fast_domain.egress.httpx_client import build_routed_async_httpx_client

logger = logging.getLogger(__name__)

GOOGLE_ISSUERS = frozenset({"https://accounts.google.com", "accounts.google.com"})
GOOGLE_ID_TOKEN_INVALID = "GOOGLE_ID_TOKEN_INVALID"
GOOGLE_EMAIL_NOT_VERIFIED = "GOOGLE_EMAIL_NOT_VERIFIED"
GOOGLE_DOMAIN_NOT_ALLOWED = "GOOGLE_DOMAIN_NOT_ALLOWED"
GOOGLE_JWKS_UNAVAILABLE = "GOOGLE_JWKS_UNAVAILABLE"
GOOGLE_TOKEN_LEEWAY_SECONDS = 60
GOOGLE_JWKS_REFRESH_COOLDOWN_SECONDS = 60
GOOGLE_HTTP_TIMEOUT_SECONDS = 10.0


@dataclass(frozen=True)
class GoogleIdentity:
    subject: str
    email: str
    email_verified: bool
    hd: str | None
    name: str | None
    picture: str | None


class GoogleIdentityError(ValueError):
    """Raised when a Google credential cannot be accepted."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class _JWKSCacheEntry:
    keys: dict[str, Any]
    fetched_at: float
    last_forced_refresh_at: float | None = None


_jwks_cache: dict[str, _JWKSCacheEntry] = {}
_jwks_locks: dict[str, asyncio.Lock] = {}


async def _fetch_google_jwks(url: str) -> dict[str, Any]:
    async with build_routed_async_httpx_client(
        profile=EGRESS_PROFILE_AUTH,
        timeout=GOOGLE_HTTP_TIMEOUT_SECONDS,
    ) as client:
        response = await client.get(url, timeout=GOOGLE_HTTP_TIMEOUT_SECONDS)
        response.raise_for_status()
        return response.json()


def _parse_jwks(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise GoogleIdentityError(GOOGLE_JWKS_UNAVAILABLE)
    keys = payload.get("keys")
    if not isinstance(keys, list):
        raise GoogleIdentityError(GOOGLE_JWKS_UNAVAILABLE)

    parsed: dict[str, Any] = {}
    for jwk in keys:
        if not isinstance(jwk, dict):
            continue
        kid = jwk.get("kid")
        if not isinstance(kid, str) or not kid:
            continue
        try:
            parsed[kid] = jwt.algorithms.RSAAlgorithm.from_jwk(jwk)
        except (KeyError, TypeError, ValueError):
            continue
    if not parsed:
        raise GoogleIdentityError(GOOGLE_JWKS_UNAVAILABLE)
    return parsed


async def _fetch_and_parse_jwks(url: str) -> dict[str, Any]:
    try:
        payload = await _fetch_google_jwks(url)
    except (httpx.HTTPError, ValueError) as exc:
        raise GoogleIdentityError(GOOGLE_JWKS_UNAVAILABLE) from exc
    return _parse_jwks(payload)


async def _load_jwks_key(kid: str, auth_config: AuthConfig) -> Any:
    url = auth_config.google_jwks_url
    ttl = max(0, auth_config.google_jwks_cache_seconds)
    lock = _jwks_locks.setdefault(url, asyncio.Lock())

    async with lock:
        now = time.monotonic()
        entry = _jwks_cache.get(url)
        if entry is None or now - entry.fetched_at >= ttl:
            last_forced_refresh_at = (
                entry.last_forced_refresh_at if entry is not None else None
            )
            entry = _JWKSCacheEntry(
                keys=await _fetch_and_parse_jwks(url),
                fetched_at=now,
                last_forced_refresh_at=last_forced_refresh_at,
            )
            _jwks_cache[url] = entry

        key = entry.keys.get(kid)
        if key is not None:
            return key

        if (
            entry.last_forced_refresh_at is None
            or now - entry.last_forced_refresh_at >= GOOGLE_JWKS_REFRESH_COOLDOWN_SECONDS
        ):
            entry.last_forced_refresh_at = now
            entry.keys = await _fetch_and_parse_jwks(url)
            entry.fetched_at = now
            key = entry.keys.get(kid)
            if key is not None:
                return key

    raise GoogleIdentityError(GOOGLE_ID_TOKEN_INVALID)


def _optional_string(claims: dict[str, Any], name: str) -> str | None:
    value = claims.get(name)
    return value if isinstance(value, str) and value.strip() else None


async def verify_google_id_token(
    id_token: str,
    *,
    auth_config: AuthConfig,
    expected_nonce: str | None = None,
    client_id: str | None = None,
    require_nonce: bool | None = None,
) -> GoogleIdentity:
    """Verify a Google ID token and return its accepted identity claims."""
    subject: str | None = None
    effective_client_id = (
        client_id if client_id is not None else auth_config.google_client_id
    )
    try:
        header = jwt.get_unverified_header(id_token)
        if header.get("alg") != "RS256":
            raise GoogleIdentityError(GOOGLE_ID_TOKEN_INVALID)
        kid = header.get("kid")
        if not isinstance(kid, str) or not kid:
            raise GoogleIdentityError(GOOGLE_ID_TOKEN_INVALID)

        key = await _load_jwks_key(kid, auth_config)
        claims = jwt.decode(
            id_token,
            key,
            algorithms=["RS256"],
            audience=effective_client_id,
            leeway=GOOGLE_TOKEN_LEEWAY_SECONDS,
            options={"require": ["aud", "iss", "exp", "iat"]},
        )
        subject = _optional_string(claims, "sub")
        email = _optional_string(claims, "email")
        if subject is None or email is None:
            raise GoogleIdentityError(GOOGLE_ID_TOKEN_INVALID)
        if claims.get("aud") != effective_client_id:
            raise GoogleIdentityError(GOOGLE_ID_TOKEN_INVALID)
        if claims.get("iss") not in GOOGLE_ISSUERS:
            raise GoogleIdentityError(GOOGLE_ID_TOKEN_INVALID)
        if claims.get("email_verified") is not True:
            raise GoogleIdentityError(GOOGLE_EMAIL_NOT_VERIFIED)

        hd = _optional_string(claims, "hd")
        allowed_domains = {
            domain.strip().lower()
            for domain in auth_config.google_allowed_domains
            if domain.strip()
        }
        if allowed_domains and (hd is None or hd.lower() not in allowed_domains):
            raise GoogleIdentityError(GOOGLE_DOMAIN_NOT_ALLOWED)

        effective_require_nonce = (
            auth_config.google_require_nonce if require_nonce is None else require_nonce
        )
        if effective_require_nonce and expected_nonce is None:
            raise GoogleIdentityError(GOOGLE_ID_TOKEN_INVALID)
        if expected_nonce is not None:
            nonce = _optional_string(claims, "nonce")
            if nonce is None or not hmac.compare_digest(nonce, expected_nonce):
                raise GoogleIdentityError(GOOGLE_ID_TOKEN_INVALID)

        return GoogleIdentity(
            subject=subject,
            email=email,
            email_verified=True,
            hd=hd,
            name=_optional_string(claims, "name"),
            picture=_optional_string(claims, "picture"),
        )
    except GoogleIdentityError as exc:
        logger.info("Google ID token rejected", extra={"reason": exc.reason})
        if subject is not None:
            logger.debug(
                "Google ID token rejected for subject",
                extra={"reason": exc.reason, "sub": subject},
            )
        raise
    except (jwt.PyJWTError, KeyError, TypeError, ValueError) as exc:
        logger.info(
            "Google ID token rejected",
            extra={"reason": GOOGLE_ID_TOKEN_INVALID},
        )
        raise GoogleIdentityError(GOOGLE_ID_TOKEN_INVALID) from exc


def _reset_google_jwks_cache() -> None:
    _jwks_cache.clear()
    _jwks_locks.clear()


__all__ = [
    "GOOGLE_DOMAIN_NOT_ALLOWED",
    "GOOGLE_EMAIL_NOT_VERIFIED",
    "GOOGLE_ID_TOKEN_INVALID",
    "GOOGLE_JWKS_UNAVAILABLE",
    "GoogleIdentity",
    "GoogleIdentityError",
    "verify_google_id_token",
]
