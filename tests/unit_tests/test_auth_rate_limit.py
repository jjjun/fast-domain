"""Unit tests for auth login rate limiting."""

import pytest
from starlette.requests import Request

from fast_domain.auth.config import AuthConfig
from fast_domain.auth.rate_limit import (
    InMemoryLoginRateLimitStore,
    RedisLoginRateLimitStore,
    build_ip_login_rate_limit_subject,
    build_login_rate_limit_subject,
    check_login_rate_limit,
    record_login_failure,
    record_login_success,
    reset_login_rate_limit_store,
)


def _request(
    *,
    client_host: str = "127.0.0.1",
    forwarded_for: str | None = None,
) -> Request:
    headers = []
    if forwarded_for is not None:
        headers.append((b"x-forwarded-for", forwarded_for.encode("ascii")))

    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/auth/login",
            "headers": headers,
            "client": (client_host, 12345),
        }
    )


def _config(**overrides) -> AuthConfig:
    config = AuthConfig(
        login_rate_limit_enabled=True,
        login_rate_limit_store="memory",
        login_rate_limit_window_seconds=60,
        login_rate_limit_max_failed_by_email=0,
        login_rate_limit_max_failed_by_ip=0,
        login_rate_limit_max_failed_by_email_ip=2,
    )
    for key, value in overrides.items():
        setattr(config, key, value)
    return config


@pytest.fixture(autouse=True)
def reset_rate_limit_store():
    reset_login_rate_limit_store()
    yield
    reset_login_rate_limit_store()


@pytest.mark.asyncio
async def test_failed_attempts_block_after_threshold():
    config = _config()
    subject = build_login_rate_limit_subject(
        _request(),
        "USER@example.com",
        config,
    )

    assert await check_login_rate_limit(subject, config) is None

    await record_login_failure(subject, config)
    assert await check_login_rate_limit(subject, config) is None

    await record_login_failure(subject, config)
    decision = await check_login_rate_limit(subject, config)

    assert decision is not None
    assert decision.retry_after > 0
    assert decision.blocked_keys == ("email_ip",)


@pytest.mark.asyncio
async def test_success_clears_email_ip_counter():
    config = _config()
    subject = build_login_rate_limit_subject(
        _request(),
        "clear-counter@example.com",
        config,
    )

    await record_login_failure(subject, config)
    await record_login_success(subject, config)
    await record_login_failure(subject, config)

    assert await check_login_rate_limit(subject, config) is None

    await record_login_failure(subject, config)
    decision = await check_login_rate_limit(subject, config)

    assert decision is not None


@pytest.mark.asyncio
async def test_google_success_does_not_clear_password_login_ip_counter():
    config = _config(login_rate_limit_max_failed_by_ip=1)
    request = _request()
    password_subject = build_login_rate_limit_subject(
        request,
        "user@example.com",
        config,
    )
    google_subject = build_ip_login_rate_limit_subject(request, config)

    await record_login_failure(password_subject, config)
    await record_login_success(google_subject, config)

    decision = await check_login_rate_limit(password_subject, config)
    assert decision is not None
    assert "ip" in decision.blocked_keys


def test_forwarded_for_header_is_not_trusted_by_default():
    config = _config(login_rate_limit_trust_forwarded_for=False)

    subject = build_login_rate_limit_subject(
        _request(client_host="10.0.0.1", forwarded_for="203.0.113.10"),
        "user@example.com",
        config,
    )
    direct_subject = build_login_rate_limit_subject(
        _request(client_host="10.0.0.1"),
        "user@example.com",
        config,
    )

    assert subject.ip_hash == direct_subject.ip_hash
    assert subject.client_ip == "10.0.0.1"


def test_forwarded_for_header_can_be_trusted_explicitly():
    config = _config(login_rate_limit_trust_forwarded_for=True)

    subject = build_login_rate_limit_subject(
        _request(client_host="10.0.0.1", forwarded_for="203.0.113.10, 10.0.0.2"),
        "user@example.com",
        config,
    )

    assert subject.client_ip == "203.0.113.10"


@pytest.mark.asyncio
async def test_memory_store_sweeps_expired_entries_on_increment():
    now = 0.0

    def clock():
        return now

    store = InMemoryLoginRateLimitStore(clock=clock)

    await store.increment("expired", 1)
    now = 2.0
    await store.increment("active", 60)

    assert await store.get("expired") is None
    assert await store.get("active") is not None


@pytest.mark.asyncio
async def test_memory_store_evicts_oldest_entries_above_limit():
    store = InMemoryLoginRateLimitStore(max_entries=2)

    await store.increment("first", 60)
    await store.increment("second", 60)
    await store.increment("third", 60)

    assert await store.get("first") is None
    assert await store.get("second") is not None
    assert await store.get("third") is not None


class _FakeRedis:
    def __init__(self):
        self.calls = []
        self.values = {}
        self.ttls = {}

    async def eval(self, script, numkeys, key, window_seconds):
        self.calls.append((script, numkeys, key, window_seconds))
        self.values[key] = self.values.get(key, 0) + 1
        ttl = self.ttls.get(key, -1)
        if ttl < 0:
            ttl = window_seconds
            self.ttls[key] = ttl
        return [self.values[key], ttl]

    async def get(self, key):
        value = self.values.get(key)
        return None if value is None else str(value)

    async def ttl(self, key):
        return self.ttls.get(key, -2)

    async def delete(self, key):
        self.values.pop(key, None)
        self.ttls.pop(key, None)


@pytest.mark.asyncio
async def test_redis_store_increment_sets_ttl_atomically():
    fake_redis = _FakeRedis()
    store = RedisLoginRateLimitStore("redis://example")
    store._redis = fake_redis

    first = await store.increment("login-key", 60)
    second = await store.increment("login-key", 60)

    assert first.count == 1
    assert first.retry_after == 60
    assert second.count == 2
    assert second.retry_after == 60
    assert len(fake_redis.calls) == 2
    assert fake_redis.calls[0][1:] == (1, "login-key", 60)


def test_tenant_changes_email_hash():
    config = _config()

    default_tenant_subject = build_login_rate_limit_subject(
        _request(),
        "user@example.com",
        config,
        "default",
    )
    other_tenant_subject = build_login_rate_limit_subject(
        _request(),
        "user@example.com",
        config,
        "acme",
    )

    assert default_tenant_subject.email_hash != other_tenant_subject.email_hash


def test_tenant_defaults_to_default_string():
    config = _config()

    explicit_default_subject = build_login_rate_limit_subject(
        _request(),
        "user@example.com",
        config,
        "default",
    )
    implicit_default_subject = build_login_rate_limit_subject(
        _request(),
        "user@example.com",
        config,
    )

    assert explicit_default_subject.email_hash == implicit_default_subject.email_hash


def test_missing_client_host_skips_ip_buckets():
    config = _config(
        login_rate_limit_max_failed_by_email=2,
        login_rate_limit_max_failed_by_ip=2,
        login_rate_limit_max_failed_by_email_ip=2,
    )
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/auth/login",
            "headers": [],
        }
    )

    subject = build_login_rate_limit_subject(request, "user@example.com", config)

    assert subject.client_ip is None
    assert subject.ip_hash is None
    assert subject.email_ip_hash is None
