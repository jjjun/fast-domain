"""Unit tests for auth login rate limiting."""

import base64
import hashlib
import hmac
import json

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

import fast_domain.auth.api.routes.register as register_route
from fast_domain.auth import rate_limit
from fast_domain.auth.config import AuthConfig
from fast_domain.auth.csrf import issue_csrf_token
from fast_domain.auth.rate_limit import (
    InMemoryRateLimitStore,
    RateLimiter,
    RedisRateLimitStore,
    build_ip_login_rate_limit_subject,
    build_login_rate_limit_subject,
    check_login_rate_limit,
    get_client_ip,
    get_rate_limiter,
    issue_login_device_token,
    rate_limit_dependency,
    record_login_failure,
    record_login_success,
    register_rate_limit_exception_handler,
    reset_rate_limit_store,
    validate_login_device_token,
)


def _request(
    *,
    client_host: str | None = "127.0.0.1",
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
            "client": None if client_host is None else (client_host, 12345),
        }
    )


def _config(**overrides) -> AuthConfig:
    config = AuthConfig(
        login_rate_limit_enabled=True,
        rate_limit_store="memory",
        login_rate_limit_window_seconds=60,
        login_rate_limit_max_failed_by_email=0,
        login_rate_limit_max_failed_by_ip=0,
        login_rate_limit_max_failed_by_email_ip=2,
    )
    for key, value in overrides.items():
        setattr(config, key, value)
    return config


def test_registration_without_client_uses_shared_unknown_bucket_and_warns_once(
    monkeypatch, caplog
):
    monkeypatch.setattr(register_route, "_unknown_client_warning_emitted", False)
    request = _request(client_host=None)
    config = _config()

    with caplog.at_level("WARNING", logger=register_route.logger.name):
        keys = [
            register_route._registration_rate_limit_key(request, config)
            for _ in range(2)
        ]

    assert keys == [register_route.REGISTRATION_UNKNOWN_CLIENT_KEY] * 2
    assert caplog.text.count(
        "Registration requests without a resolvable client address share a single rate-limit bucket."
    ) == 1


async def test_failed_attempts_block_after_threshold():
    config = _config()
    subject = build_login_rate_limit_subject(
        _request(),
        "USER@example.com",
        config,
        "default",
    )

    assert await check_login_rate_limit(subject, config) is None

    await record_login_failure(subject, config)
    assert await check_login_rate_limit(subject, config) is None

    await record_login_failure(subject, config)
    decision = await check_login_rate_limit(subject, config)

    assert decision is not None
    assert decision.retry_after > 0
    assert decision.blocked_keys == ("email_ip",)


async def test_success_clears_email_ip_counter():
    config = _config()
    subject = build_login_rate_limit_subject(
        _request(),
        "clear-counter@example.com",
        config,
        "default",
    )

    await record_login_failure(subject, config)
    await record_login_success(subject, config)
    await record_login_failure(subject, config)

    assert await check_login_rate_limit(subject, config) is None

    await record_login_failure(subject, config)
    decision = await check_login_rate_limit(subject, config)

    assert decision is not None


def _device_token_with_payload(token: str, config: AuthConfig, **updates: object) -> str:
    encoded_payload, _encoded_signature = token.split(".", 1)
    padding = "=" * (-len(encoded_payload) % 4)
    payload = json.loads(base64.urlsafe_b64decode(encoded_payload + padding))
    payload.update(updates)
    encoded_payload = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).rstrip(b"=").decode("ascii")
    signing_key = hmac.new(
        (config.secret_key or config.private_key).encode("utf-8"),
        rate_limit.LOGIN_DEVICE_TOKEN_DOMAIN,
        hashlib.sha256,
    ).digest()
    signature = hmac.new(signing_key, encoded_payload.encode("ascii"), hashlib.sha256).digest()
    encoded_signature = base64.urlsafe_b64encode(signature).rstrip(b"=").decode("ascii")
    return f"{encoded_payload}.{encoded_signature}"


def test_login_device_token_round_trip_and_rejects_wrong_tenant_or_email():
    config = _config(secret_key="login-device-test-secret")
    subject = build_login_rate_limit_subject(
        _request(), "USER@example.com", config, "default"
    )
    token = issue_login_device_token(subject, config, "default")

    assert token is not None
    nonce_hash = validate_login_device_token(token, subject, config, "default")
    encoded_payload = token.split(".", 1)[0]
    payload = json.loads(
        base64.urlsafe_b64decode(encoded_payload + "=" * (-len(encoded_payload) % 4))
    )
    assert set(payload) == {"version", "tenant", "email_hash", "nonce", "issued_at"}
    assert nonce_hash == hashlib.sha256(payload["nonce"].encode("utf-8")).hexdigest()
    assert validate_login_device_token(token, subject, config, "another-tenant") is None

    other_email_subject = build_login_rate_limit_subject(
        _request(), "other@example.com", config, "default"
    )
    assert validate_login_device_token(token, other_email_subject, config, "default") is None


def test_login_device_token_rejects_tampering_and_wrong_version():
    config = _config(secret_key="login-device-test-secret")
    subject = build_login_rate_limit_subject(
        _request(), "user@example.com", config, "default"
    )
    token = issue_login_device_token(subject, config, "default")
    assert token is not None

    signature = token.rsplit(".", 1)[1]
    tampered_signature = ("A" if signature[0] != "A" else "B") + signature[1:]
    assert validate_login_device_token(
        f"{token.rsplit('.', 1)[0]}.{tampered_signature}", subject, config, "default"
    ) is None

    wrong_version = _device_token_with_payload(token, config, version=2)
    assert validate_login_device_token(wrong_version, subject, config, "default") is None


def test_login_device_token_rejects_expired_tokens(monkeypatch):
    config = _config(
        secret_key="login-device-test-secret",
        login_device_cookie_max_age_seconds=60,
    )
    subject = build_login_rate_limit_subject(
        _request(), "user@example.com", config, "default"
    )
    monkeypatch.setattr(rate_limit.time, "time", lambda: 1000)
    token = issue_login_device_token(subject, config, "default")

    monkeypatch.setattr(rate_limit.time, "time", lambda: 1061)
    assert validate_login_device_token(token, subject, config, "default") is None


def test_csrf_token_is_not_a_login_device_token(test_config):
    test_config.auth.secret_key = "login-device-test-secret"
    config = _config(secret_key="login-device-test-secret")
    subject = build_login_rate_limit_subject(
        _request(), "user@example.com", config, "default"
    )

    csrf_token = issue_csrf_token("auth-cookie")

    assert validate_login_device_token(csrf_token, subject, config, "default") is None


async def test_valid_device_cookie_skips_only_email_bucket():
    config = _config(
        login_rate_limit_max_failed_by_email=1,
        login_rate_limit_max_failed_by_ip=1,
        login_rate_limit_max_failed_by_email_ip=1,
        login_rate_limit_max_failed_by_device=2,
        login_rate_limit_trust_forwarded_for=True,
    )
    first_subject = build_login_rate_limit_subject(
        _request(forwarded_for="203.0.113.1"), "user@example.com", config, "default"
    )
    device_subject = build_login_rate_limit_subject(
        _request(forwarded_for="203.0.113.2"), "user@example.com", config, "default"
    )
    await record_login_failure(first_subject, config)

    assert await check_login_rate_limit(device_subject, config, device_nonce_hash="device-hash") is None
    await record_login_failure(
        device_subject, config, device_nonce_hash="device-hash"
    )
    decision = await check_login_rate_limit(
        device_subject, config, device_nonce_hash="device-hash"
    )

    assert decision is not None
    assert decision.blocked_keys == ("ip", "email_ip")


async def test_device_limit_removes_email_bucket_exemption():
    config = _config(
        login_rate_limit_max_failed_by_email=1,
        login_rate_limit_max_failed_by_email_ip=0,
        login_rate_limit_max_failed_by_device=2,
        login_rate_limit_trust_forwarded_for=True,
    )
    attacker_subject = build_login_rate_limit_subject(
        _request(forwarded_for="203.0.113.1"), "user@example.com", config, "default"
    )
    device_subject = build_login_rate_limit_subject(
        _request(forwarded_for="203.0.113.2"), "user@example.com", config, "default"
    )
    await record_login_failure(attacker_subject, config)

    assert await check_login_rate_limit(
        device_subject, config, device_nonce_hash="device-hash"
    ) is None
    await record_login_failure(device_subject, config, device_nonce_hash="device-hash")
    assert await check_login_rate_limit(
        device_subject, config, device_nonce_hash="device-hash"
    ) is None
    await record_login_failure(device_subject, config, device_nonce_hash="device-hash")
    decision = await check_login_rate_limit(
        device_subject, config, device_nonce_hash="device-hash"
    )

    assert decision is not None
    assert decision.blocked_keys == ("email", "device")


async def test_disabled_device_cookie_ignores_cookie_and_preserves_email_limit():
    config = _config(
        secret_key="login-device-test-secret",
        login_rate_limit_max_failed_by_email=1,
        login_device_cookie_enabled=False,
    )
    subject = build_login_rate_limit_subject(
        _request(), "user@example.com", config, "default"
    )
    token = issue_login_device_token(subject, config, "default")

    assert token is None
    await record_login_failure(subject, config)
    assert validate_login_device_token("any-cookie-value", subject, config, "default") is None
    decision = await check_login_rate_limit(
        subject, config, device_nonce_hash="device-hash"
    )

    assert decision is not None
    assert decision.blocked_keys == ("email",)


async def test_google_success_does_not_clear_password_login_ip_counter():
    config = _config(login_rate_limit_max_failed_by_ip=1)
    request = _request()
    password_subject = build_login_rate_limit_subject(
        request,
        "user@example.com",
        config,
        "default",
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
        "default",
    )
    direct_subject = build_login_rate_limit_subject(
        _request(client_host="10.0.0.1"),
        "user@example.com",
        config,
        "default",
    )

    assert subject.ip_hash == direct_subject.ip_hash
    assert subject.client_ip == "10.0.0.1"


def test_forwarded_for_header_can_be_trusted_explicitly():
    config = _config(login_rate_limit_trust_forwarded_for=True)

    subject = build_login_rate_limit_subject(
        _request(client_host="10.0.0.1", forwarded_for="203.0.113.10, 10.0.0.2"),
        "user@example.com",
        config,
        "default",
    )

    assert subject.client_ip == "203.0.113.10"


async def _client_ip_behind_uvicorn_proxy_headers(
    *,
    peer: str,
    forwarded_for: str,
    trusted_hosts: str,
    trust_forwarded_for: bool = False,
) -> str | None:
    """Resolve get_client_ip() inside uvicorn's ProxyHeadersMiddleware.

    fast_domain.run leaves uvicorn's proxy_headers on, so this middleware
    rewrites scope["client"] before the app reads request.client.host.
    """
    config = _config(login_rate_limit_trust_forwarded_for=trust_forwarded_for)
    resolved: list[str | None] = []

    async def app(scope, receive, send):
        resolved.append(get_client_ip(Request(scope), config))

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        pass

    middleware = ProxyHeadersMiddleware(app, trusted_hosts=trusted_hosts)
    await middleware(
        {
            "type": "http",
            "method": "POST",
            "path": "/auth/login",
            "headers": [(b"x-forwarded-for", forwarded_for.encode("ascii"))],
            "client": (peer, 12345),
        },
        receive,
        send,
    )
    return resolved[0]


@pytest.mark.parametrize(
    ("peer", "forwarded_for", "trusted_hosts", "expected"),
    [
        pytest.param(
            "127.0.0.1", "203.0.113.7", "127.0.0.1", "203.0.113.7",
            id="loopback-proxy-replaces-header",
        ),
        pytest.param(
            "127.0.0.1", "6.6.6.6, 203.0.113.7", "127.0.0.1", "203.0.113.7",
            id="loopback-proxy-appends-to-forged-header",
        ),
        pytest.param(
            "127.0.0.1",
            "6.6.6.6, 203.0.113.7, 10.1.2.3",
            "127.0.0.1,10.0.0.0/8",
            "203.0.113.7",
            id="two-trusted-hops-with-cidr",
        ),
        pytest.param(
            "192.168.10.50", "198.51.100.99", "127.0.0.1", "192.168.10.50",
            id="untrusted-lan-peer-forges-header",
        ),
        pytest.param(
            "::1", "203.0.113.7", "127.0.0.1", "::1",
            id="ipv6-loopback-proxy-not-in-default-list",
        ),
        pytest.param(
            "::1", "203.0.113.7", "127.0.0.1,::1", "203.0.113.7",
            id="ipv6-loopback-proxy-in-list",
        ),
    ],
)
async def test_uvicorn_proxy_headers_resolve_client_ip_with_forwarded_flag_off(
    peer, forwarded_for, trusted_hosts, expected
):
    client_ip = await _client_ip_behind_uvicorn_proxy_headers(
        peer=peer,
        forwarded_for=forwarded_for,
        trusted_hosts=trusted_hosts,
    )

    assert client_ip == expected


async def test_trust_forwarded_for_flag_bypasses_uvicorn_peer_check():
    lan_peer_ip = await _client_ip_behind_uvicorn_proxy_headers(
        peer="192.168.10.50",
        forwarded_for="198.51.100.99",
        trusted_hosts="127.0.0.1",
        trust_forwarded_for=True,
    )
    appended_ip = await _client_ip_behind_uvicorn_proxy_headers(
        peer="127.0.0.1",
        forwarded_for="6.6.6.6, 203.0.113.7",
        trusted_hosts="127.0.0.1",
        trust_forwarded_for=True,
    )

    assert lan_peer_ip == "198.51.100.99"
    assert appended_ip == "6.6.6.6"


async def test_memory_store_sweeps_expired_entries_on_increment():
    now = 0.0

    def clock():
        return now

    store = InMemoryRateLimitStore(clock=clock)

    await store.increment("expired", 1)
    now = 2.0
    await store.increment("active", 60)

    assert await store.get("expired") is None
    assert await store.get("active") is not None


async def test_memory_store_evicts_oldest_entries_above_limit():
    store = InMemoryRateLimitStore(max_entries=2)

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
        return self._increment(script, numkeys, key, window_seconds)

    def eval_sync(self, script, numkeys, key, window_seconds):
        return self._increment(script, numkeys, key, window_seconds)

    def _increment(self, script, numkeys, key, window_seconds):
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


class _FakeSyncRedis:
    def __init__(self, fake_redis):
        self.fake_redis = fake_redis

    def eval(self, script, numkeys, key, window_seconds):
        return self.fake_redis.eval_sync(script, numkeys, key, window_seconds)


async def test_redis_store_increment_sets_ttl_atomically():
    fake_redis = _FakeRedis()
    store = RedisRateLimitStore("redis://example")
    store._redis = fake_redis
    store._sync_redis = _FakeSyncRedis(fake_redis)

    first = await store.increment("login-key", 60)
    second = store.increment_sync("login-key", 60)
    third = await store.increment("login-key", 60)

    assert first.count == 1
    assert first.retry_after == 60
    assert second.count == 2
    assert second.retry_after == 60
    assert third.count == 3
    assert len(fake_redis.calls) == 3
    assert fake_redis.calls[0][1:] == (1, "login-key", 60)


async def test_named_rate_limiter_enforces_limit_with_redis_store():
    fake_redis = _FakeRedis()
    store = RedisRateLimitStore("redis://example")
    store._redis = fake_redis
    limiter = RateLimiter("redis-user-write", limit=1, window_seconds=30, store=store)

    assert await limiter.consume("user-1") is None
    assert await limiter.consume("user-1") == 30


async def test_named_rate_limiter_uses_fixed_window_and_resets():
    now = 0.0
    store = InMemoryRateLimitStore(clock=lambda: now)
    limiter = RateLimiter("user-write", limit=2, window_seconds=10, store=store)

    assert await limiter.consume("user-1") is None
    assert await limiter.consume("user-1") is None
    retry_after = await limiter.consume("user-1")

    assert retry_after == 10
    now = 10.0
    assert await limiter.consume("user-1") is None


async def test_named_rate_limiter_hashes_and_isolates_keys():
    store = InMemoryRateLimitStore()
    limiter = RateLimiter("user-write", limit=1, window_seconds=60, store=store)
    another_limiter = RateLimiter("other-write", limit=1, window_seconds=60, store=store)

    assert await limiter.consume("private-user-key") is None
    assert await limiter.consume("private-user-key") is not None
    assert await limiter.consume("another-user-key") is None
    assert await another_limiter.consume("private-user-key") is None
    assert "private-user-key" not in " ".join(store._items)


async def test_named_rate_limiter_shares_counts_between_sync_and_async_calls():
    store = InMemoryRateLimitStore()
    limiter = RateLimiter("mixed", limit=2, window_seconds=60, store=store)

    assert await limiter.consume("key") is None
    assert limiter.consume_sync("key") is None
    assert await limiter.consume("key") is not None


async def test_get_rate_limiter_uses_shared_configured_store(test_config):
    reset_rate_limit_store()
    test_config.auth.rate_limit_store = "memory"

    limiter = get_rate_limiter("factory-test", limit=1, window_seconds=60)
    second_limiter = get_rate_limiter("factory-test", limit=1, window_seconds=60)

    assert isinstance(limiter, RateLimiter)
    assert await limiter.consume("key") is None
    assert await second_limiter.consume("key") is not None


def test_rate_limit_dependency_returns_generic_429_and_isolates_keys(test_config):
    reset_rate_limit_store()
    test_config.auth.rate_limit_store = "memory"
    app = FastAPI()
    register_rate_limit_exception_handler(app)
    dependency = rate_limit_dependency(
        "dependency-test",
        limit=1,
        window_seconds=60,
        key_fn=lambda request: request.headers["x-user-key"],
    )

    @app.get("/resource", dependencies=[Depends(dependency)])
    async def get_resource():
        return {"ok": True}

    client = TestClient(app)
    first = client.get("/resource", headers={"X-User-Key": "user-1-private"})
    blocked = client.get("/resource", headers={"X-User-Key": "user-1-private"})
    another_user = client.get("/resource", headers={"X-User-Key": "user-2-private"})

    assert first.status_code == 200
    assert blocked.status_code == 429
    assert blocked.json() == {
        "detail": "Too many requests. Please try again later.",
        "retry_after": int(blocked.headers["Retry-After"]),
    }
    assert another_user.status_code == 200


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

    subject = build_login_rate_limit_subject(request, "user@example.com", config, "default")

    assert subject.client_ip is None
    assert subject.ip_hash is None
    assert subject.email_ip_hash is None
