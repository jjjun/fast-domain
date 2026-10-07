"""Unit tests for auth login rate limiting."""

import base64
import hashlib
import hmac
import json

from starlette.requests import Request

from fast_domain.auth import rate_limit
from fast_domain.auth.config import AuthConfig
from fast_domain.auth.csrf import issue_csrf_token
from fast_domain.auth.rate_limit import (
    InMemoryLoginRateLimitStore,
    RedisLoginRateLimitStore,
    build_ip_login_rate_limit_subject,
    build_login_rate_limit_subject,
    check_login_rate_limit,
    issue_login_device_token,
    record_login_failure,
    record_login_success,
    validate_login_device_token,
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
