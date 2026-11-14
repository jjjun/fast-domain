"""In-memory and Redis fixed-window rate-limit stores."""

from __future__ import annotations

import time
from dataclasses import dataclass
from threading import Lock
from typing import Protocol

from fast_domain.auth.config import AuthConfig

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
REDIS_DECREMENT_SCRIPT = """
local count = tonumber(redis.call("GET", KEYS[1]))
if not count then
  return 0
end
if count <= 1 then
  redis.call("DEL", KEYS[1])
  return 0
end
return redis.call("DECR", KEYS[1])
"""


@dataclass(frozen=True)
class RateLimitCounter:
    """Current fixed-window counter state."""

    count: int
    retry_after: int


class RateLimitStore(Protocol):
    async def get(self, key: str) -> RateLimitCounter | None:
        """Return an active counter or None when the key is not currently set."""

    async def increment(self, key: str, window_seconds: int) -> RateLimitCounter:
        """Increment a fixed-window counter and return its new state."""

    def increment_sync(self, key: str, window_seconds: int) -> RateLimitCounter:
        """Synchronously increment a fixed-window counter and return its new state."""

    async def decrement(self, key: str) -> None:
        """Give back one increment without extending or creating the window.

        A missing or expired counter is left alone, and a counter that reaches
        zero is removed so the next increment starts a new window.
        """

    async def clear(self, key: str) -> None:
        """Clear a fixed-window counter."""


class InMemoryRateLimitStore:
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
        self._lock = Lock()

    async def get(self, key: str) -> RateLimitCounter | None:
        with self._lock:
            return self._get_unlocked(key)

    async def increment(self, key: str, window_seconds: int) -> RateLimitCounter:
        return self.increment_sync(key, window_seconds)

    def increment_sync(self, key: str, window_seconds: int) -> RateLimitCounter:
        with self._lock:
            now = self._clock()
            self._sweep_expired_unlocked(now=now)
            current = self._get_unlocked(key, now=now)
            if current is None:
                expires_at = now + max(1, window_seconds)
                self._items[key] = (1, expires_at)
                self._evict_over_limit_unlocked()
                return RateLimitCounter(count=1, retry_after=max(1, window_seconds))

            count, expires_at = self._items[key]
            count += 1
            self._items[key] = (count, expires_at)
            return RateLimitCounter(
                count=count,
                retry_after=max(1, int(expires_at - now)),
            )

    async def decrement(self, key: str) -> None:
        with self._lock:
            if self._get_unlocked(key) is None:
                return

            count, expires_at = self._items[key]
            if count <= 1:
                self._items.pop(key, None)
            else:
                self._items[key] = (count - 1, expires_at)

    async def clear(self, key: str) -> None:
        with self._lock:
            self._items.pop(key, None)

    def _get_unlocked(
        self,
        key: str,
        *,
        now: float | None = None,
    ) -> RateLimitCounter | None:
        item = self._items.get(key)
        if item is None:
            return None

        current_time = self._clock() if now is None else now
        count, expires_at = item
        if expires_at <= current_time:
            self._items.pop(key, None)
            return None

        return RateLimitCounter(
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


class RedisRateLimitStore:
    """Redis fixed-window store for multi-process deployments."""

    def __init__(self, redis_url: str) -> None:
        self._redis_url = redis_url
        self._redis = None
        self._sync_redis = None

    async def get(self, key: str) -> RateLimitCounter | None:
        redis = self._get_redis()
        count = await redis.get(key)
        if count is None:
            return None

        retry_after = await redis.ttl(key)
        if retry_after is None or retry_after < 0:
            retry_after = 1

        return RateLimitCounter(
            count=int(count),
            retry_after=max(1, int(retry_after)),
        )

    async def increment(self, key: str, window_seconds: int) -> RateLimitCounter:
        redis = self._get_redis()
        count, retry_after = await redis.eval(
            REDIS_INCREMENT_SCRIPT,
            1,
            key,
            max(1, window_seconds),
        )

        return RateLimitCounter(
            count=int(count),
            retry_after=max(1, int(retry_after)),
        )

    def increment_sync(self, key: str, window_seconds: int) -> RateLimitCounter:
        redis = self._get_sync_redis()
        count, retry_after = redis.eval(
            REDIS_INCREMENT_SCRIPT,
            1,
            key,
            max(1, window_seconds),
        )

        return RateLimitCounter(
            count=int(count),
            retry_after=max(1, int(retry_after)),
        )

    async def decrement(self, key: str) -> None:
        redis = self._get_redis()
        await redis.eval(REDIS_DECREMENT_SCRIPT, 1, key)

    async def clear(self, key: str) -> None:
        redis = self._get_redis()
        await redis.delete(key)

    def _get_redis(self):
        if self._redis is None:
            try:
                from redis.asyncio import from_url
            except ImportError as exc:  # pragma: no cover - dependency is optional
                raise RuntimeError("config.auth.rate_limit_store='redis' requires redis") from exc

            self._redis = from_url(self._redis_url, decode_responses=True)

        return self._redis

    def _get_sync_redis(self):
        if self._sync_redis is None:
            try:
                from redis import Redis
            except ImportError as exc:  # pragma: no cover - dependency is optional
                raise RuntimeError("config.auth.rate_limit_store='redis' requires redis") from exc

            self._sync_redis = Redis.from_url(self._redis_url, decode_responses=True)

        return self._sync_redis


_memory_store = InMemoryRateLimitStore()
_redis_stores: dict[str, RedisRateLimitStore] = {}


def reset_rate_limit_store() -> None:
    """Reset cached in-memory counters.

    Tests use this to prevent process-local counters from leaking between cases.
    Redis-backed stores are intentionally not flushed here.
    """

    global _memory_store
    _memory_store = InMemoryRateLimitStore()


def _get_store(config: AuthConfig) -> RateLimitStore:
    store_name = config.rate_limit_store.strip().lower()
    if store_name == "memory":
        return _memory_store

    if store_name == "redis":
        if not config.rate_limit_redis_url:
            raise RuntimeError(
                "config.auth.rate_limit_redis_url must be set when "
                "config.auth.rate_limit_store='redis'"
            )

        return _redis_stores.setdefault(
            config.rate_limit_redis_url,
            RedisRateLimitStore(config.rate_limit_redis_url),
        )

    raise RuntimeError(
        "config.auth.rate_limit_store must be either 'memory' or 'redis'"
    )


__all__ = [
    "InMemoryRateLimitStore",
    "RateLimitCounter",
    "RateLimitStore",
    "RedisRateLimitStore",
    "reset_rate_limit_store",
]
