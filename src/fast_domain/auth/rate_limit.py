"""Login failure rate limiting for auth routes."""

from __future__ import annotations

import hmac
import ipaddress
import logging
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from hashlib import sha256

from fastapi import Request, status
from fastapi.responses import JSONResponse

from fast_domain.auth._config import load_auth_runtime
from fast_domain.auth._signed_token import sign_claims, verify_claims
from fast_domain.auth.config import AuthConfig
from fast_domain.auth.rate_limit_store import (
    InMemoryRateLimitStore,
    RateLimitCounter,
    RateLimitStore,
    RedisRateLimitStore,
    _get_store,
    reset_rate_limit_store,
)

logger = logging.getLogger(__name__)


LOGIN_RATE_LIMIT_KEY_PREFIX = "auth:login:failed"
LOGIN_DEVICE_TOKEN_VERSION = 1
LOGIN_DEVICE_TOKEN_DOMAIN = b"fast-domain:login-device:v1"
RATE_LIMIT_DETAIL = "Too many requests. Please try again later."
# One IPv6 subscriber normally controls a whole network of this size.
IPV6_CLIENT_PREFIX_LENGTH = 64


class RateLimitExceeded(Exception):
    """Raised by a rate-limit dependency when its fixed window is exhausted."""

    def __init__(self, retry_after: int) -> None:
        super().__init__(RATE_LIMIT_DETAIL)
        self.retry_after = retry_after


class RateLimiter:
    """Named fixed-window rate limiter backed by the configured shared store."""

    def __init__(
        self,
        name: str,
        *,
        limit: int,
        window_seconds: int,
        store: RateLimitStore,
    ) -> None:
        if not name.strip():
            raise ValueError("Rate limiter name must not be blank")
        if limit <= 0:
            raise ValueError("Rate limiter limit must be greater than zero")
        if window_seconds <= 0:
            raise ValueError("Rate limiter window_seconds must be greater than zero")

        self.name = name
        self.limit = limit
        self.window_seconds = window_seconds
        self._store = store

    async def consume(self, key: str) -> int | None:
        """Consume one request and return retry seconds when the limit is exceeded."""
        counter = await self._store.increment(self._key(key), self.window_seconds)
        return counter.retry_after if counter.count > self.limit else None

    def consume_sync(self, key: str) -> int | None:
        """Synchronously consume one request and return retry seconds when blocked."""
        counter = self._store.increment_sync(self._key(key), self.window_seconds)
        return counter.retry_after if counter.count > self.limit else None

    def _key(self, key: str) -> str:
        return f"ratelimit:{self.name}:{_hash_identifier(key)}"


def get_rate_limiter(name: str, *, limit: int, window_seconds: int) -> RateLimiter:
    """Build a named limiter using the store configured on ``config.auth``."""
    auth_config = load_auth_runtime().auth
    return RateLimiter(
        name,
        limit=limit,
        window_seconds=window_seconds,
        store=_get_store(auth_config),
    )


def rate_limit_dependency(
    name: str,
    *,
    limit: int,
    window_seconds: int,
    key_fn: Callable[[Request], str],
) -> Callable[..., Awaitable[None]]:
    """Return a FastAPI dependency that rejects requests over a named limit."""
    limiter = get_rate_limiter(name, limit=limit, window_seconds=window_seconds)

    async def check_rate_limit(request: Request) -> None:
        retry_after = await limiter.consume(key_fn(request))
        if retry_after is not None:
            raise RateLimitExceeded(retry_after)

    return check_rate_limit


async def handle_rate_limit_exceeded(
    _request: Request,
    exception: RateLimitExceeded,
) -> JSONResponse:
    """Build the generic JSON response used by rate-limit dependencies."""
    return JSONResponse(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        headers={"Retry-After": str(exception.retry_after)},
        content={"detail": RATE_LIMIT_DETAIL, "retry_after": exception.retry_after},
    )


def register_rate_limit_exception_handler(app) -> None:
    """Register the generic 429 response handler on a FastAPI application."""
    app.add_exception_handler(RateLimitExceeded, handle_rate_limit_exceeded)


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
    client_ip = get_client_ip(request, config)
    email_hash = _hash_identifier(f"{tenant}:{email}" if email else f"{tenant}:unknown")
    ip_hash = _hash_identifier(client_rate_limit_key(client_ip)) if client_ip else None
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
    client_ip = get_client_ip(request, config)
    return LoginRateLimitSubject(
        email_hash=None,
        ip_hash=_hash_identifier(client_rate_limit_key(client_ip)) if client_ip else None,
        email_ip_hash=None,
        client_ip=client_ip,
    )


async def reserve_login_attempt(
    subject: LoginRateLimitSubject,
    config: AuthConfig,
    *,
    device_nonce_hash: str | None = None,
) -> LoginRateLimitDecision | None:
    """Reserve one login attempt before password verification.

    Each bucket is incremented first and blocks when its new count exceeds its
    limit, so at most ``limit`` attempts per bucket reach verification in a
    window even when they run concurrently. A blocked request gives every
    increment back. An admitted attempt stays counted as a failure until
    ``record_login_success`` or ``release_login_attempt`` returns it.
    """

    if not config.login_rate_limit_enabled:
        return None

    store = _get_store(config)
    buckets = _reserved_buckets(subject, config, device_nonce_hash)
    window_seconds = config.login_rate_limit_window_seconds
    counters: dict[str, RateLimitCounter] = {}
    email_exempt = False
    # The device bucket goes first: while it has room, the device cookie
    # exempts this attempt from the email limit.
    device_bucket = next((b for b in buckets if b.key_type == "device"), None)
    if device_bucket is not None:
        device_counter = await store.increment(device_bucket.key, window_seconds)
        counters[device_bucket.key_type] = device_counter
        email_exempt = device_counter.count <= device_bucket.limit
    for bucket in buckets:
        if bucket.key_type not in counters:
            counters[bucket.key_type] = await store.increment(bucket.key, window_seconds)

    blocked = [
        bucket
        for bucket in buckets
        if counters[bucket.key_type].count > bucket.limit
        and not (bucket.key_type == "email" and email_exempt)
    ]
    if blocked:
        await _release_buckets(store, buckets)
        blocked_keys = [bucket.key_type for bucket in blocked]
        logger.info(
            "login rate limit blocked request",
            extra={"blocked_keys": blocked_keys, "client_ip": subject.client_ip},
        )
        retry_after = max(counters[key].retry_after for key in blocked_keys)
        return LoginRateLimitDecision(
            retry_after=max(1, retry_after),
            blocked_keys=tuple(blocked_keys),
        )

    for bucket in buckets:
        counter = counters[bucket.key_type]
        if counter.count >= bucket.limit:
            logger.info(
                "login rate limit counter reached threshold",
                extra={
                    "key_type": bucket.key_type,
                    "client_ip": subject.client_ip,
                    "retry_after": counter.retry_after,
                },
            )

    return None


async def release_login_attempt(
    subject: LoginRateLimitSubject,
    config: AuthConfig,
    *,
    device_nonce_hash: str | None = None,
) -> None:
    """Give back a reserved attempt that did not end in a credential failure."""

    if not config.login_rate_limit_enabled:
        return

    await _release_buckets(
        _get_store(config),
        _reserved_buckets(subject, config, device_nonce_hash),
    )


async def record_login_success(
    subject: LoginRateLimitSubject,
    config: AuthConfig,
    *,
    device_nonce_hash: str | None = None,
) -> None:
    """Clear the narrow email+IP counter and release the other reserved attempts.

    Broader email, IP and device counters keep the failures recorded earlier;
    only the successful attempt's own reservation is taken out of them.
    """

    if not config.login_rate_limit_enabled:
        return

    store = _get_store(config)
    for bucket in _reserved_buckets(subject, config, device_nonce_hash):
        if bucket.key_type == "email_ip":
            await store.clear(bucket.key)
        else:
            await store.decrement(bucket.key)


async def _release_buckets(
    store: RateLimitStore,
    buckets: tuple[LoginRateLimitBucket, ...],
) -> None:
    for bucket in buckets:
        await store.decrement(bucket.key)


def _reserved_buckets(
    subject: LoginRateLimitSubject,
    config: AuthConfig,
    device_nonce_hash: str | None,
) -> tuple[LoginRateLimitBucket, ...]:
    if not config.login_device_cookie_enabled:
        device_nonce_hash = None
    return _buckets(subject, config, device_nonce_hash=device_nonce_hash)


def _buckets(
    subject: LoginRateLimitSubject,
    config: AuthConfig,
    *,
    device_nonce_hash: str | None = None,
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

    device_bucket = _device_bucket(device_nonce_hash, config)
    if device_bucket is not None:
        buckets.append(device_bucket)

    return tuple(buckets)


def _device_bucket(
    device_nonce_hash: str | None,
    config: AuthConfig,
) -> LoginRateLimitBucket | None:
    if config.login_rate_limit_max_failed_by_device <= 0 or device_nonce_hash is None:
        return None
    return LoginRateLimitBucket(
        key_type="device",
        key=f"{LOGIN_RATE_LIMIT_KEY_PREFIX}:device:{device_nonce_hash}",
        limit=config.login_rate_limit_max_failed_by_device,
    )


def issue_login_device_token(
    subject: LoginRateLimitSubject,
    config: AuthConfig,
    tenant: str,
) -> str | None:
    """Issue a signed device cookie token after a successful password login."""
    if not config.login_device_cookie_enabled or subject.email_hash is None:
        return None

    claims = {
        "version": LOGIN_DEVICE_TOKEN_VERSION,
        "tenant": tenant,
        "email_hash": subject.email_hash,
        "nonce": secrets.token_urlsafe(32),
        "issued_at": int(time.time()),
    }
    return sign_claims(claims, _login_device_signing_key(config))


def validate_login_device_token(
    token: str | None,
    subject: LoginRateLimitSubject,
    config: AuthConfig,
    tenant: str,
) -> str | None:
    """Return the nonce hash when a device token is valid for this login.

    A token that is not valid gives ``None``, whatever text it holds: a
    malformed token is rejected, it does not raise. Key material that cannot
    be encoded as UTF-8 signs no token, so every token gives ``None`` with it.

    The only error raised for a token is the ``RuntimeError`` of a
    configuration without key material (see ``_login_device_signing_key``),
    and only for a token whose two parts decode.
    """
    if (
        not config.login_device_cookie_enabled
        or not token
        or subject.email_hash is None
        or config.login_device_cookie_max_age_seconds <= 0
    ):
        return None
    if not isinstance(token, str) or "." not in token:
        return None

    encoded_payload, encoded_signature = token.split(".", 1)
    try:
        payload = verify_claims(
            encoded_payload,
            encoded_signature,
            lambda: _login_device_signing_key(config),
        )
    except UnicodeError:
        # Key material that cannot be encoded signs no token.
        return None
    if payload is None:
        return None
    if (
        type(payload.get("version")) is not int
        or payload["version"] != LOGIN_DEVICE_TOKEN_VERSION
    ):
        return None
    if payload.get("tenant") != tenant or payload.get("email_hash") != subject.email_hash:
        return None

    nonce = payload.get("nonce")
    issued_at = payload.get("issued_at")
    if not isinstance(nonce, str) or not nonce or type(issued_at) is not int:
        return None
    age_seconds = int(time.time()) - issued_at
    if age_seconds < 0 or age_seconds > config.login_device_cookie_max_age_seconds:
        return None

    try:
        nonce_bytes = nonce.encode("utf-8")
    except UnicodeEncodeError:
        # JSON text can carry a lone surrogate, which the issuer never writes.
        return None
    return sha256(nonce_bytes).hexdigest()


def _login_device_signing_key(config: AuthConfig) -> bytes:
    secret = config.secret_key or config.private_key
    if not secret:
        raise RuntimeError("Login device cookies require configured authentication key material")
    return hmac.new(secret.encode("utf-8"), LOGIN_DEVICE_TOKEN_DOMAIN, sha256).digest()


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


def get_client_ip(request: Request, config: AuthConfig) -> str | None:
    """Return the full client address of a request, for logs and other records.

    Pass it through ``client_rate_limit_key`` before using it as a rate-limit key.
    """
    if config.login_rate_limit_trust_forwarded_for:
        forwarded_for = request.headers.get("x-forwarded-for")
        if forwarded_for:
            candidate = forwarded_for.split(",", 1)[0].strip()
            if candidate:
                return candidate

    if request.client is None or not request.client.host:
        return None

    return request.client.host


def client_rate_limit_key(client_ip: str) -> str:
    """Return the text that identifies a client address in a rate-limit key.

    An IPv6 client is identified by its /64 network, because it can take a new
    address inside that network for every request. An IPv4-mapped IPv6 address
    gives its IPv4 address. An IPv4 address, and text that is not an IP
    address, is returned unchanged.
    """
    try:
        address = ipaddress.ip_address(client_ip)
    except ValueError:
        return client_ip
    if address.version == 4:
        return client_ip
    if address.ipv4_mapped is not None:
        return str(address.ipv4_mapped)
    # int() drops the zone id, which IPv6Network can otherwise keep.
    network = ipaddress.IPv6Network((int(address), IPV6_CLIENT_PREFIX_LENGTH), strict=False)
    return str(network)


def _hash_identifier(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


__all__ = [
    "InMemoryRateLimitStore",
    "RateLimitCounter",
    "LoginRateLimitDecision",
    "RateLimitExceeded",
    "RateLimiter",
    "RateLimitStore",
    "LoginRateLimitSubject",
    "RedisRateLimitStore",
    "build_ip_login_rate_limit_subject",
    "build_login_rate_limit_subject",
    "client_rate_limit_key",
    "get_client_ip",
    "get_rate_limiter",
    "handle_rate_limit_exceeded",
    "issue_login_device_token",
    "rate_limit_dependency",
    "register_rate_limit_exception_handler",
    "record_login_success",
    "release_login_attempt",
    "reserve_login_attempt",
    "reset_rate_limit_store",
    "validate_login_device_token",
]
