"""Login failure rate limiting for auth routes."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from hashlib import sha256

from fastapi import Request, status
from fastapi.responses import JSONResponse

from fast_domain.auth.config import AuthConfig
from fast_domain.auth.rate_limit_store import (
    InMemoryLoginRateLimitStore,
    LoginRateLimitCounter,
    LoginRateLimitStore,
    RedisLoginRateLimitStore,
    _get_store,
    reset_login_rate_limit_store,
)

logger = logging.getLogger(__name__)


LOGIN_RATE_LIMIT_KEY_PREFIX = "auth:login:failed"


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


def build_login_rate_limit_subject(
    request: Request,
    username: str,
    config: AuthConfig,
    tenant: str,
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
    "LoginRateLimitStore",
    "LoginRateLimitSubject",
    "RedisLoginRateLimitStore",
    "build_ip_login_rate_limit_subject",
    "build_login_rate_limit_subject",
    "check_login_rate_limit",
    "record_login_failure",
    "record_login_success",
    "reset_login_rate_limit_store",
]
