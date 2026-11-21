"""Shared JWKS fetch, cache and refresh-cooldown logic for RSA signing keys.

Google ID token verification (``fast_domain.auth.google``) and the MCP external
IdP verifier (``fast_domain.ai.api.external_auth``) both resolve signing keys
through ``load_jwks_key``. The cache is keyed by JWKS URL and holds one lock per
URL, so concurrent requests share a single fetch.

A failed fetch starts a per-URL cooldown (``JWKS_FETCH_FAILURE_COOLDOWN_SECONDS``)
during which no fetch is made, so an IdP outage costs at most one HTTP timeout
per cooldown instead of one per request. While a refresh of an expired key set
fails or is suppressed, a ``kid`` that the expired key set contains is still
served for a bounded time (``JWKS_STALE_GRACE_SECONDS``).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
import jwt

from fast_domain.egress.config import EGRESS_PROFILE_AUTH
from fast_domain.egress.httpx_client import build_routed_async_httpx_client

logger = logging.getLogger(__name__)

JWKS_REFRESH_COOLDOWN_SECONDS = 60
JWKS_HTTP_TIMEOUT_SECONDS = 10.0
# No fetch for a URL for this long after a failed fetch.
JWKS_FETCH_FAILURE_COOLDOWN_SECONDS = 30
# Upper bound on how long an expired key set may be served while refreshing
# fails; the effective grace is also capped at the TTL of the call.
JWKS_STALE_GRACE_SECONDS = 300

JWKSFetcher = Callable[[str], Awaitable[Any]]


class JWKSUnavailableError(Exception):
    """Raised when a key set cannot be fetched, parsed or is empty."""


class JWKSKeyNotFoundError(Exception):
    """Raised when ``kid`` is unknown after the permitted refresh."""


@dataclass
class _JWKSCacheEntry:
    # A URL whose first fetch failed has an entry without keys and without
    # ``fetched_at``; ``failed_at`` records the failure for the cooldown.
    keys: dict[str, Any] = field(default_factory=dict)
    fetched_at: float | None = None
    last_forced_refresh_at: float | None = None
    failed_at: float | None = None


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


def _within_stale_bound(entry: _JWKSCacheEntry, ttl: float) -> bool:
    """Whether the cached key set is young enough to serve while refreshing fails."""
    if entry.fetched_at is None:
        return False
    age = time.monotonic() - entry.fetched_at
    return age < ttl + min(ttl, JWKS_STALE_GRACE_SECONDS)


def _log_fetch_failure(
    url: str, error: JWKSUnavailableError, entry: _JWKSCacheEntry, ttl: float
) -> None:
    # Never include the kid, token content or the response body.
    cause = error.__cause__
    logger.warning(
        "JWKS fetch failed: url=%s error=%s cause=%s cached_key_set_usable=%s",
        url,
        error,
        type(cause).__name__ if cause is not None else "none",
        _within_stale_bound(entry, ttl),
    )


async def _refresh_keys(
    url: str,
    fetch: JWKSFetcher,
    entry: _JWKSCacheEntry,
    now: float,
    ttl: float,
) -> None:
    """Fetch the key set into ``entry`` unless the failure cooldown is active.

    Raises ``JWKSUnavailableError`` when the fetch fails or is suppressed by the
    cooldown. The cached keys and their fetch time are left untouched then.
    """
    if (
        entry.failed_at is not None
        and now - entry.failed_at < JWKS_FETCH_FAILURE_COOLDOWN_SECONDS
    ):
        raise JWKSUnavailableError("JWKS fetch skipped during the failure cooldown")
    try:
        entry.keys = await _fetch_and_parse(url, fetch)
    except JWKSUnavailableError as exc:
        # Read the clock again: the cooldown counts from the failure, not from
        # the start of an attempt that may have spent a full HTTP timeout.
        entry.failed_at = time.monotonic()
        _log_fetch_failure(url, exc, entry, ttl)
        raise
    entry.fetched_at = now
    entry.failed_at = None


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

    A failed fetch starts a cooldown of ``JWKS_FETCH_FAILURE_COOLDOWN_SECONDS``
    for the URL. While it is active no fetch is made (neither for an expired key
    set nor for a forced refresh) and the call is handled as if the fetch had
    failed, so one failing IdP costs at most one HTTP timeout per cooldown. A
    successful fetch clears the cooldown. Each failed fetch logs one WARNING.

    When refreshing an expired key set fails or is suppressed, a ``kid`` that
    the expired key set contains is still returned while the key set is younger
    than ``ttl_seconds + min(ttl_seconds, JWKS_STALE_GRACE_SECONDS)``. Any other
    ``kid`` raises ``JWKSUnavailableError``, because the server cannot tell
    whether the key exists. Stale keys are never served without a failed or
    suppressed refresh.

    ``fetch`` defaults to ``fetch_jwks``, looked up at call time so tests can
    replace it.

    Raises:
        JWKSUnavailableError: the key set could not be fetched or parsed and no
            usable cached key exists for ``kid``.
        JWKSKeyNotFoundError: ``kid`` is not in the key set.
    """
    if fetch is None:
        fetch = fetch_jwks
    ttl = max(0, ttl_seconds)
    lock = _locks.setdefault(url, asyncio.Lock())

    async with lock:
        now = time.monotonic()
        entry = _cache.setdefault(url, _JWKSCacheEntry())
        if entry.fetched_at is None or now - entry.fetched_at >= ttl:
            try:
                await _refresh_keys(url, fetch, entry, now, ttl)
            except JWKSUnavailableError:
                key = entry.keys.get(kid) if _within_stale_bound(entry, ttl) else None
                if key is None:
                    raise
                return key

        key = entry.keys.get(kid)
        if key is not None:
            return key

        if (
            entry.last_forced_refresh_at is None
            or now - entry.last_forced_refresh_at >= JWKS_REFRESH_COOLDOWN_SECONDS
        ):
            entry.last_forced_refresh_at = now
            await _refresh_keys(url, fetch, entry, now, ttl)
            key = entry.keys.get(kid)
            if key is not None:
                return key

    raise JWKSKeyNotFoundError("Unknown key id")


def reset_jwks_cache() -> None:
    """Drop every cached key set and lock (for tests)."""
    _cache.clear()
    _locks.clear()


__all__ = [
    "JWKS_FETCH_FAILURE_COOLDOWN_SECONDS",
    "JWKS_HTTP_TIMEOUT_SECONDS",
    "JWKS_REFRESH_COOLDOWN_SECONDS",
    "JWKS_STALE_GRACE_SECONDS",
    "JWKSKeyNotFoundError",
    "JWKSUnavailableError",
    "fetch_jwks",
    "load_jwks_key",
    "reset_jwks_cache",
]
