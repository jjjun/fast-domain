"""Login failure rate limiting for auth routes."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from hashlib import sha256
from typing import Protocol

from fastapi import Request, status
from fastapi.responses import JSONResponse

from fast_domain.auth.config import AuthConfig

logger = logging.getLogger(__name__)


LOGIN_RATE_LIMIT_KEY_PREFIX = "auth:login:failed"
DEFAULT_MEMORY_MAX_ENTRIES = 10_000
REDIS_INCREMENT_SCRIPT = """
local count = redis.call("INCR", KEYS[1])
local ttl = redis.call("TTL", KEYS[1])
if ttl < 0 then
  ttl = tonumber(ARGV[1])
  redis.call("EXPIRE", KEYS[1], ttl)
end
return {count, ttl}
"""


@dataclass(frozen=True)
class LoginRateLimitBucket:
    """One configured counter key for a login attempt."""

    key_type: str
    key: str
    limit: int


@dataclass(frozen=True)
class LoginRateLimitSubject:
    """Normalized identifiers used by login rate limiting."""

    email_hash: str | None
    ip_hash: str | None
    email_ip_hash: str | None
    client_ip: str | None


@dataclass(frozen=True)
class LoginRateLimitCounter:
    """Current fixed-window counter state."""

    count: int
    retry_after: int


@dataclass(frozen=True)
class LoginRateLimitDecision:
    """Decision returned when a login attempt must be blocked."""

    retry_after: int
    blocked_keys: tuple[str, ...]


def build_rate_limit_response(
    decision: LoginRateLimitDecision,
    auth_config: AuthConfig,
) -> JSONResponse:
    """Build the common login rate-limit response."""
    return JSONResponse(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        headers={"Retry-After": str(decision.retry_after)},
        content={
            "detail": auth_config.login_rate_limit_detail,
            "retry_after": decision.retry_after,
        },
    )


class LoginRateLimitStore(Protocol):
    async def get(self, key: str) -> LoginRateLimitCounter | None:
        """Return an active counter or None when the key is not currently set."""

    async def increment(self, key: str, window_seconds: int) -> LoginRateLimitCounter:
        """Increment a fixed-window counter and return its new state."""

    async def clear(self, key: str) -> None:
        """Clear a fixed-window counter."""


class InMemoryLoginRateLimitStore:
    """Process-local fixed-window store for tests and local development."""

    def __init__(
        self,
        *,
        clock=time.monotonic,
        max_entries: int = DEFAULT_MEMORY_MAX_ENTRIES,
    ) -> None:
        self._clock = clock
        self._max_entries = max(1, max_entries)
        self._items: dict[str, tuple[int, float]] = {}
        self._lock = asyncio.Lock()

    async def get(self, key: str) -> LoginRateLimitCounter | None:
        async with self._lock:
            return self._get_unlocked(key)

    async def increment(self, key: str, window_seconds: int) -> LoginRateLimitCounter:
        async with self._lock:
            now = self._clock()
            self._sweep_expired_unlocked(now=now)
            current = self._get_unlocked(key, now=now)
            if current is None:
                expires_at = now + max(1, window_seconds)
                self._items[key] = (1, expires_at)
                self._evict_over_limit_unlocked()
                return LoginRateLimitCounter(count=1, retry_after=max(1, window_seconds))

            count, expires_at = self._items[key]
            count += 1
            self._items[key] = (count, expires_at)
            return LoginRateLimitCounter(
                count=count,
                retry_after=max(1, int(expires_at - now)),
            )

    async def clear(self, key: str) -> None:
        async with self._lock:
            self._items.pop(key, None)

    def _get_unlocked(
        self,
        key: str,
        *,
        now: float | None = None,
    ) -> LoginRateLimitCounter | None:
        item = self._items.get(key)
        if item is None:
            return None

        current_time = self._clock() if now is None else now
        count, expires_at = item
        if expires_at <= current_time:
            self._items.pop(key, None)
            return None

        return LoginRateLimitCounter(
            count=count,
            retry_after=max(1, int(expires_at - current_time)),
        )

    def _sweep_expired_unlocked(self, *, now: float) -> None:
        expired_keys = [
            key
            for key, (_count, expires_at) in self._items.items()
            if expires_at <= now
        ]
        for key in expired_keys:
            self._items.pop(key, None)

    def _evict_over_limit_unlocked(self) -> None:
        excess = len(self._items) - self._max_entries
        if excess <= 0:
            return

        oldest_keys = sorted(
            self._items,
            key=lambda key: self._items[key][1],
        )[:excess]
        for key in oldest_keys:
            self._items.pop(key, None)


class RedisLoginRateLimitStore:
    """Redis fixed-window store for multi-process deployments."""

    def __init__(self, redis_url: str) -> None:
        self._redis_url = redis_url
        self._redis = None

    async def get(self, key: str) -> LoginRateLimitCounter | None:
        redis = self._get_redis()
        count = await redis.get(key)
        if count is None:
            return None

        retry_after = await redis.ttl(key)
        if retry_after is None or retry_after < 0:
            retry_after = 1

        return LoginRateLimitCounter(
            count=int(count),
            retry_after=max(1, int(retry_after)),
        )

    async def increment(self, key: str, window_seconds: int) -> LoginRateLimitCounter:
        redis = self._get_redis()
        count, retry_after = await redis.eval(
            REDIS_INCREMENT_SCRIPT,
            1,
            key,
            max(1, window_seconds),
        )

        return LoginRateLimitCounter(
            count=int(count),
            retry_after=max(1, int(retry_after)),
        )

    async def clear(self, key: str) -> None:
        redis = self._get_redis()
        await redis.delete(key)

    def _get_redis(self):
        if self._redis is None:
            try:
                from redis.asyncio import from_url
            except ImportError as exc:  # pragma: no cover - dependency is optional
                raise RuntimeError(
                    "config.auth.login_rate_limit_store='redis' requires redis"
                ) from exc

            self._redis = from_url(self._redis_url, decode_responses=True)

        return self._redis


_memory_store = InMemoryLoginRateLimitStore()
_redis_stores: dict[str, RedisLoginRateLimitStore] = {}


def reset_login_rate_limit_store() -> None:
    """Reset cached in-memory counters.

    Tests use this to prevent process-local counters from leaking between cases.
    Redis-backed stores are intentionally not flushed here.
    """

    global _memory_store
    _memory_store = InMemoryLoginRateLimitStore()


def build_login_rate_limit_subject(
    request: Request,
    username: str,
    config: AuthConfig,
    tenant: str = "default",
) -> LoginRateLimitSubject:
    """Build non-secret, hashed identifiers for a login attempt.

    ``tenant`` is folded into the email-based hash so two independent
    accounts with the same email in different tenants do not share a
    failure counter.
    """

    email = (username or "").strip().lower()
    client_ip = _get_client_ip(request, config)
    email_hash = _hash_identifier(f"{tenant}:{email}" if email else f"{tenant}:unknown")
    ip_hash = _hash_identifier(client_ip) if client_ip else None
    email_ip_hash = _hash_identifier(f"{email_hash}:{ip_hash}") if ip_hash else None

    return LoginRateLimitSubject(
        email_hash=email_hash,
        ip_hash=ip_hash,
        email_ip_hash=email_ip_hash,
        client_ip=client_ip,
    )


def build_ip_login_rate_limit_subject(
    request: Request,
    config: AuthConfig,
) -> LoginRateLimitSubject:
    """Build an IP-only subject when identity is unknown before verification."""
    client_ip = _get_client_ip(request, config)
    return LoginRateLimitSubject(
        email_hash=None,
        ip_hash=_hash_identifier(client_ip) if client_ip else None,
        email_ip_hash=None,
        client_ip=client_ip,
    )


async def check_login_rate_limit(
    subject: LoginRateLimitSubject,
    config: AuthConfig,
) -> LoginRateLimitDecision | None:
    """Return a block decision before password verification when limits are hit."""

    if not config.login_rate_limit_enabled:
        return None

    store = _get_store(config)
    retry_after = 0
    blocked_keys: list[str] = []

    for bucket in _buckets(subject, config):
        counter = await store.get(bucket.key)
        if counter is None or counter.count < bucket.limit:
            continue
        retry_after = max(retry_after, counter.retry_after)
        blocked_keys.append(bucket.key_type)

    if not blocked_keys:
        return None

    logger.info(
        "login rate limit blocked request",
        extra={"blocked_keys": blocked_keys, "client_ip": subject.client_ip},
    )

    return LoginRateLimitDecision(
        retry_after=max(1, retry_after),
        blocked_keys=tuple(blocked_keys),
    )


async def record_login_failure(
    subject: LoginRateLimitSubject,
    config: AuthConfig,
) -> None:
    """Record a failed credential attempt after authentication rejects it."""

    if not config.login_rate_limit_enabled:
        return

    store = _get_store(config)
    for bucket in _buckets(subject, config):
        counter = await store.increment(bucket.key, config.login_rate_limit_window_seconds)
        if counter.count >= bucket.limit:
            logger.info(
                "login rate limit counter reached threshold",
                extra={
                    "key_type": bucket.key_type,
                    "client_ip": subject.client_ip,
                    "retry_after": counter.retry_after,
                },
            )


async def record_login_success(
    subject: LoginRateLimitSubject,
    config: AuthConfig,
) -> None:
    """Clear the narrow email+IP failure counter after a successful login."""

    if not config.login_rate_limit_enabled:
        return

    bucket = _email_ip_bucket(subject, config)
    if bucket is None:
        return

    await _get_store(config).clear(bucket.key)


def _buckets(
    subject: LoginRateLimitSubject,
    config: AuthConfig,
) -> tuple[LoginRateLimitBucket, ...]:
    buckets: list[LoginRateLimitBucket] = []
    if config.login_rate_limit_max_failed_by_email > 0 and subject.email_hash:
        buckets.append(
            LoginRateLimitBucket(
                key_type="email",
                key=f"{LOGIN_RATE_LIMIT_KEY_PREFIX}:email:{subject.email_hash}",
                limit=config.login_rate_limit_max_failed_by_email,
            )
        )
    if config.login_rate_limit_max_failed_by_ip > 0 and subject.ip_hash:
        buckets.append(
            LoginRateLimitBucket(
                key_type="ip",
                key=f"{LOGIN_RATE_LIMIT_KEY_PREFIX}:ip:{subject.ip_hash}",
                limit=config.login_rate_limit_max_failed_by_ip,
            )
        )

    email_ip_bucket = _email_ip_bucket(subject, config)
    if email_ip_bucket is not None:
        buckets.append(email_ip_bucket)

    return tuple(buckets)


def _email_ip_bucket(
    subject: LoginRateLimitSubject,
    config: AuthConfig,
) -> LoginRateLimitBucket | None:
    if config.login_rate_limit_max_failed_by_email_ip <= 0:
        return None
    if subject.email_ip_hash is None:
        return None

    return LoginRateLimitBucket(
        key_type="email_ip",
        key=f"{LOGIN_RATE_LIMIT_KEY_PREFIX}:email_ip:{subject.email_ip_hash}",
        limit=config.login_rate_limit_max_failed_by_email_ip,
    )


def _get_store(config: AuthConfig) -> LoginRateLimitStore:
    store_name = config.login_rate_limit_store.strip().lower()
    if store_name == "memory":
        return _memory_store

    if store_name == "redis":
        if not config.login_rate_limit_redis_url:
            raise RuntimeError(
                "config.auth.login_rate_limit_redis_url must be set when "
                "config.auth.login_rate_limit_store='redis'"
            )

        return _redis_stores.setdefault(
            config.login_rate_limit_redis_url,
            RedisLoginRateLimitStore(config.login_rate_limit_redis_url),
        )

    raise RuntimeError(
        "config.auth.login_rate_limit_store must be either 'memory' or 'redis'"
    )


def _get_client_ip(request: Request, config: AuthConfig) -> str | None:
    if config.login_rate_limit_trust_forwarded_for:
        forwarded_for = request.headers.get("x-forwarded-for")
        if forwarded_for:
            candidate = forwarded_for.split(",", 1)[0].strip()
            if candidate:
                return candidate

    if request.client is None or not request.client.host:
        return None

    return request.client.host


def _hash_identifier(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


__all__ = [
    "InMemoryLoginRateLimitStore",
    "LoginRateLimitCounter",
    "LoginRateLimitDecision",
    "LoginRateLimitSubject",
    "RedisLoginRateLimitStore",
    "build_ip_login_rate_limit_subject",
    "build_login_rate_limit_subject",
    "check_login_rate_limit",
    "record_login_failure",
    "record_login_success",
    "reset_login_rate_limit_store",
]
