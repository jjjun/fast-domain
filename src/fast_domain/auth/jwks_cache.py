"""Shared JWKS fetch, cache and refresh-cooldown logic for RSA signing keys.

Google ID token verification (``fast_domain.auth.google``) and the MCP external
IdP verifier (``fast_domain.ai.api.external_auth``) both resolve signing keys
through ``load_jwks_key``. The cache is keyed by JWKS URL and holds one lock per
URL, so concurrent requests share a single fetch.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx
import jwt

from fast_domain.egress.config import EGRESS_PROFILE_AUTH
from fast_domain.egress.httpx_client import build_routed_async_httpx_client

JWKS_REFRESH_COOLDOWN_SECONDS = 60
JWKS_HTTP_TIMEOUT_SECONDS = 10.0

JWKSFetcher = Callable[[str], Awaitable[Any]]


class JWKSUnavailableError(Exception):
    """Raised when a key set cannot be fetched, parsed or is empty."""


class JWKSKeyNotFoundError(Exception):
    """Raised when ``kid`` is unknown after the permitted refresh."""


@dataclass
class _JWKSCacheEntry:
    keys: dict[str, Any]
    fetched_at: float
    last_forced_refresh_at: float | None = None


_cache: dict[str, _JWKSCacheEntry] = {}
_locks: dict[str, asyncio.Lock] = {}


async def fetch_jwks(url: str) -> Any:
    """Fetch the raw JWKS document through the ``auth`` egress profile."""
    async with build_routed_async_httpx_client(
        profile=EGRESS_PROFILE_AUTH,
        timeout=JWKS_HTTP_TIMEOUT_SECONDS,
    ) as client:
        response = await client.get(url, timeout=JWKS_HTTP_TIMEOUT_SECONDS)
        response.raise_for_status()
        return response.json()


def _parse_jwks(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise JWKSUnavailableError("JWKS document is not an object")
    keys = payload.get("keys")
    if not isinstance(keys, list):
        raise JWKSUnavailableError("JWKS document has no key list")

    parsed: dict[str, Any] = {}
    for jwk in keys:
        if not isinstance(jwk, dict):
            continue
        kid = jwk.get("kid")
        if not isinstance(kid, str) or not kid:
            continue
        try:
            parsed[kid] = jwt.algorithms.RSAAlgorithm.from_jwk(jwk)
        except (jwt.PyJWTError, KeyError, TypeError, ValueError):
            continue
    if not parsed:
        raise JWKSUnavailableError("JWKS document has no usable RSA key")
    return parsed


async def _fetch_and_parse(url: str, fetch: JWKSFetcher) -> dict[str, Any]:
    try:
        payload = await fetch(url)
    except (httpx.HTTPError, ValueError) as exc:
        raise JWKSUnavailableError("JWKS fetch failed") from exc
    return _parse_jwks(payload)


async def load_jwks_key(
    url: str,
    kid: str,
    *,
    ttl_seconds: int | float,
    fetch: JWKSFetcher | None = None,
) -> Any:
    """Return the RSA public key for ``kid`` from the key set at ``url``.

    The key set is cached for ``ttl_seconds``. An unknown ``kid`` triggers at
    most one forced refresh per ``JWKS_REFRESH_COOLDOWN_SECONDS`` per URL, so
    random ``kid`` values cannot make the server fetch on every request.

    ``fetch`` defaults to ``fetch_jwks``, looked up at call time so tests can
    replace it.

    Raises:
        JWKSUnavailableError: the key set could not be fetched or parsed.
        JWKSKeyNotFoundError: ``kid`` is not in the key set.
    """
    if fetch is None:
        fetch = fetch_jwks
    ttl = max(0, ttl_seconds)
    lock = _locks.setdefault(url, asyncio.Lock())

    async with lock:
        now = time.monotonic()
        entry = _cache.get(url)
        if entry is None or now - entry.fetched_at >= ttl:
            last_forced_refresh_at = (
                entry.last_forced_refresh_at if entry is not None else None
            )
            entry = _JWKSCacheEntry(
                keys=await _fetch_and_parse(url, fetch),
                fetched_at=now,
                last_forced_refresh_at=last_forced_refresh_at,
            )
            _cache[url] = entry

        key = entry.keys.get(kid)
        if key is not None:
            return key

        if (
            entry.last_forced_refresh_at is None
            or now - entry.last_forced_refresh_at >= JWKS_REFRESH_COOLDOWN_SECONDS
        ):
            entry.last_forced_refresh_at = now
            entry.keys = await _fetch_and_parse(url, fetch)
            entry.fetched_at = now
            key = entry.keys.get(kid)
            if key is not None:
                return key

    raise JWKSKeyNotFoundError("Unknown key id")


def reset_jwks_cache() -> None:
    """Drop every cached key set and lock (for tests)."""
    _cache.clear()
    _locks.clear()


__all__ = [
    "JWKS_HTTP_TIMEOUT_SECONDS",
    "JWKS_REFRESH_COOLDOWN_SECONDS",
    "JWKSKeyNotFoundError",
    "JWKSUnavailableError",
    "fetch_jwks",
    "load_jwks_key",
    "reset_jwks_cache",
]
