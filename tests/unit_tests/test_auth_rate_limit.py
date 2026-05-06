"""Unit tests for auth login rate limiting."""

import pytest
from starlette.requests import Request

from fast_domain.auth.config import AuthConfig
from fast_domain.auth.rate_limit import (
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
