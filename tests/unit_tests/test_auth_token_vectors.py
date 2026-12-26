"""Wire-format vectors and malformed-input tables for the signed auth tokens.

``validate_csrf_token`` (``fast_domain.auth.csrf``) and
``validate_login_device_token`` (``fast_domain.auth.rate_limit``) verify
HMAC-signed tokens. The token literals below were issued by fast-domain at
commit aaaa2e66, before the two modules shared one codec. A later change must
keep validating them in exactly this spelling, because browsers echo a token
as it was issued. The clocks are frozen, so the vectors do not expire.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from fast_domain.auth import csrf, rate_limit
from fast_domain.auth.config import AuthConfig
from fast_domain.auth.csrf import validate_csrf_token
from fast_domain.auth.rate_limit import (
    LoginRateLimitSubject,
    validate_login_device_token,
)

SECRET_A = "vector-secret-key-A-0123456789abcdef0123"
SECRET_B = "vector-secret-key-B-fedcba9876543210fedc"
SECRET_NON_ASCII = "s\u00e9cret-\u043a\u043b\u044e\u0447-\u9375-0123456789abcdef0123456789"
PRIVATE_KEY = (
    "-----BEGIN PRIVATE KEY-----\nvector-key-material\n-----END PRIVATE KEY-----\n"
)


@dataclass(frozen=True)
class CsrfVector:
    id: str
    secret_key: str | None
    private_key: str | None
    cookie_token: str
    expires: int
    token: str


@dataclass(frozen=True)
class DeviceVector:
    id: str
    secret_key: str | None
    private_key: str | None
    tenant: str
    email_hash: str
    max_age: int
    issued_at: int
    token: str
    nonce_hash: str


CSRF_VECTORS = [
    CsrfVector(
        id="ascii-secret",
        secret_key=SECRET_A,
        private_key=None,
        cookie_token="access-token-A",
        expires=1_900_000_900,
        token=(
            "eyJjb29raWUiOiJkMTI1YmVjNjZkNDVkNjc5Y2FmMmMxNDkzZDhlMTg5YzQwZTMwMTVm"
            "ODY5YzllMDBhMTA0MjYxNjdkOTNiMmU1IiwiZXhwaXJlcyI6MTkwMDAwMDkwMCwibm9u"
            "Y2UiOiJJbmI4MlhCSmYtRDJIYklaUmttN3ZhOFZVQXpjVzVQWSJ9"
            ".otqDEDR2xUuWc8d26TQyMO6QNC8Lv6bvmi8ZGBhZKOo"
        ),
    ),
    CsrfVector(
        id="other-secret-short-ttl",
        secret_key=SECRET_B,
        private_key=None,
        cookie_token="access-token-A",
        expires=1_900_000_060,
        token=(
            "eyJjb29raWUiOiJkMTI1YmVjNjZkNDVkNjc5Y2FmMmMxNDkzZDhlMTg5YzQwZTMwMTVm"
            "ODY5YzllMDBhMTA0MjYxNjdkOTNiMmU1IiwiZXhwaXJlcyI6MTkwMDAwMDA2MCwibm9u"
            "Y2UiOiJPMzBKM3pRV0xaZFFSTTJIM3FOUXZIMmtkWDczT1lveiJ9"
            ".VIbWp5Gl6BZAFIdFO2npp05J3dh1FsX3nVprPLjMwqk"
        ),
    ),
    CsrfVector(
        id="non-ascii-secret-jwt-cookie",
        secret_key=SECRET_NON_ASCII,
        private_key=None,
        cookie_token="eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJl",
        expires=1_900_001_023,
        token=(
            "eyJjb29raWUiOiIwNTg0ZDQwMTlhYjBkYTZmZWU0YmU0YzA3ZWRmMjZlMTQwZjk3OGFh"
            "Nzk3MGEzZGMyM2UyYzg5YmY1Y2I1N2U2IiwiZXhwaXJlcyI6MTkwMDAwMTAyMywibm9u"
            "Y2UiOiJSa3lJY3dQd1VzZ2NqZzZxS1hkblFDbm9EcndIMk9zTiJ9"
            ".Hh4EUliDnqzGzmiGyDqOhr5RAiG1z-bXQLpQgLyWK6c"
        ),
    ),
    CsrfVector(
        id="private-key-fallback",
        secret_key=None,
        private_key=PRIVATE_KEY,
        cookie_token="access-token-B",
        expires=1_900_000_900,
        token=(
            "eyJjb29raWUiOiI4YzM2YzBlYWZkOGFiY2ZiY2IwOTYyYjZhNzY0NDUwMWQ4NzRkZjYz"
            "YzczYmEwMWI1YmM4ZjZkNTg0ZTBkZjc2IiwiZXhwaXJlcyI6MTkwMDAwMDkwMCwibm9u"
            "Y2UiOiJWMjVINEduRnlCUTZEc0J0R3AwdUtFQ3B5QlNPSk93UCJ9"
            ".70ai9hb5Kb0mJaxMxF20WFyllwL6xS-2Z5XoOYvKnlY"
        ),
    ),
    CsrfVector(
        id="non-ascii-cookie",
        secret_key=SECRET_A,
        private_key=None,
        cookie_token="cookie-\u00e9-\u5024",
        expires=2_000_086_400,
        token=(
            "eyJjb29raWUiOiIwOTZlZWFkNTZkYzc2MmQyZjhlNjkzNDJhMjM3NTJjYTIzNGZlZjJj"
            "MDUyZTBhYzVhYzA5NDg3MmFiNGRhNWJjIiwiZXhwaXJlcyI6MjAwMDA4NjQwMCwibm9u"
            "Y2UiOiJLNFJLMWYxN3Qxa2s1aFVlb3hkRG9xdjVCRGRCLUNTLSJ9"
            ".noufbcAn1e9G6vNEApU6FmvNlRRgJ0USwk60BAS2T1o"
        ),
    ),
]

DEVICE_VECTORS = [
    DeviceVector(
        id="default-tenant",
        secret_key=SECRET_A,
        private_key=None,
        tenant="default",
        email_hash="a" * 64,
        max_age=2_592_000,
        issued_at=1_900_000_000,
        token=(
            "eyJlbWFpbF9oYXNoIjoiYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFh"
            "YWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYSIsImlzc3VlZF9hdCI6MTkwMDAwMDAw"
            "MCwibm9uY2UiOiJQanRmcTlwS2FjNlh1VUZPYWN5LUdXR1VhYU9icHNOTzlMd1NRQWRZ"
            "dGgwIiwidGVuYW50IjoiZGVmYXVsdCIsInZlcnNpb24iOjF9"
            ".HPfYSsThPVk4KKqbKyRk7F1Ev8HRO1GU35ptq66_pSI"
        ),
        nonce_hash="f541e4e189aabb45cd678bb7af9698051c8ce9b258cda0cca7a23ac89e91665b",
    ),
    DeviceVector(
        id="tenant-a",
        secret_key=SECRET_A,
        private_key=None,
        tenant="a",
        email_hash="a" * 64,
        max_age=2_592_000,
        issued_at=1_900_000_000,
        token=(
            "eyJlbWFpbF9oYXNoIjoiYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFh"
            "YWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYWFhYSIsImlzc3VlZF9hdCI6MTkwMDAwMDAw"
            "MCwibm9uY2UiOiJXNWotVGFRc2lXcmZsQlluem9Ral90RVhMX0lQLVFYRUc4REtRX3hZ"
            "WDFvIiwidGVuYW50IjoiYSIsInZlcnNpb24iOjF9"
            ".IL8DbpWbKuJ4RFyn92E6bikdHlZ9LDqdJ3-l5r-VWoc"
        ),
        nonce_hash="dddbca0a97bc91f357e8ca6416c8bd32db4dfe19dc153e974fe67b92de2f6d67",
    ),
    DeviceVector(
        id="other-secret-short-age",
        secret_key=SECRET_B,
        private_key=None,
        tenant="default",
        email_hash="b" * 64,
        max_age=60,
        issued_at=1_900_000_500,
        token=(
            "eyJlbWFpbF9oYXNoIjoiYmJiYmJiYmJiYmJiYmJiYmJiYmJiYmJiYmJiYmJiYmJiYmJi"
            "YmJiYmJiYmJiYmJiYmJiYmJiYmJiYmJiYmJiYiIsImlzc3VlZF9hdCI6MTkwMDAwMDUw"
            "MCwibm9uY2UiOiJNellvQ0tRQWRpZk1SRVVicE1BVm1uOGc5UkRNclg0anRGOTBfcjRB"
            "a3l3IiwidGVuYW50IjoiZGVmYXVsdCIsInZlcnNpb24iOjF9"
            ".lu8HexgNbJ9A52MfcmQjIKspZibmA-e3FLfTlMyV6A4"
        ),
        nonce_hash="add33ee606e55c0e73bcf7910a7cca5bbd525db668901f2afc888539ab03e1eb",
    ),
    DeviceVector(
        id="non-ascii-secret-and-tenant",
        secret_key=SECRET_NON_ASCII,
        private_key=None,
        tenant="t\u00e9nant-\u5e97",
        email_hash="0123456789abcdef" * 4,
        max_age=3_600,
        issued_at=1_900_000_000,
        token=(
            "eyJlbWFpbF9oYXNoIjoiMDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWYwMTIz"
            "NDU2Nzg5YWJjZGVmMDEyMzQ1Njc4OWFiY2RlZiIsImlzc3VlZF9hdCI6MTkwMDAwMDAw"
            "MCwibm9uY2UiOiI5Q21hc1ptcmJGakh2ZXRZbUh1NUc0d3JsMTJrdERod2J6ejZEUTg0"
            "cms0IiwidGVuYW50IjoidFx1MDBlOW5hbnQtXHU1ZTk3IiwidmVyc2lvbiI6MX0"
            ".UsqWm_ncfQjuQFWfmIqAybIqx3yboExs1DVpQauDUXI"
        ),
        nonce_hash="46579d83c89bd0dc1fe128fbaaac6fc4b88f237060c1aef2511d198bc62c7eaf",
    ),
    DeviceVector(
        id="private-key-fallback",
        secret_key=None,
        private_key=PRIVATE_KEY,
        tenant="default",
        email_hash="c" * 64,
        max_age=2_592_000,
        issued_at=2_000_000_000,
        token=(
            "eyJlbWFpbF9oYXNoIjoiY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2Nj"
            "Y2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjY2NjYyIsImlzc3VlZF9hdCI6MjAwMDAwMDAw"
            "MCwibm9uY2UiOiJvUTVpSW9BOU0zaE9ZQ3hZMGlRT3I1TVBjbmpWR2oyMXBjSV96MmUy"
            "ZzdZIiwidGVuYW50IjoiZGVmYXVsdCIsInZlcnNpb24iOjF9"
            ".DhDOm7frz1zh0Tvq5l2MGcsY3b_blecsRUfb8OdSz54"
        ),
        nonce_hash="0b176ded83f6901f8fba604f1d1a318bc14dfca0909efd917d222671367a4ae4",
    ),
]

# Both validators are exercised against the first vector of their kind. The
# two vectors share a secret, so each is "a token of the other kind" for the
# other validator.
CSRF_BASE = CSRF_VECTORS[0]
CSRF_PAYLOAD, CSRF_SIGNATURE = CSRF_BASE.token.rsplit(".", 1)
DEVICE_BASE = DEVICE_VECTORS[0]
DEVICE_PAYLOAD, DEVICE_SIGNATURE = DEVICE_BASE.token.split(".", 1)

# Well-formed base64url whose decoded JSON nests deeper than the parser allows.
DEEP_JSON = b"[" * 100_000


def _b64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _json(claims: object) -> bytes:
    return json.dumps(claims, separators=(",", ":"), sort_keys=True).encode("utf-8")


def _signed(payload: bytes | str, key: bytes) -> str:
    """Sign a payload (raw bytes, or already encoded text) the way both issuers do."""
    encoded_payload = payload if isinstance(payload, str) else _b64url(payload)
    signature = hmac.new(key, encoded_payload.encode("ascii"), hashlib.sha256).digest()
    return f"{encoded_payload}.{_b64url(signature)}"


def _csrf_key(secret: str = SECRET_A) -> bytes:
    return secret.encode("utf-8")


def _device_key(secret: str = SECRET_A) -> bytes:
    return hmac.new(
        secret.encode("utf-8"), rate_limit.LOGIN_DEVICE_TOKEN_DOMAIN, hashlib.sha256
    ).digest()


def _insert(text: str, junk: str, position: int = 5) -> str:
    return text[:position] + junk + text[position:]


def _flip_first(text: str) -> str:
    return ("A" if text[0] != "A" else "B") + text[1:]


def _csrf_claims(**updates: object) -> dict[str, object]:
    claims: dict[str, object] = {
        "cookie": hashlib.sha256(CSRF_BASE.cookie_token.encode("utf-8")).hexdigest(),
        "expires": CSRF_BASE.expires,
        "nonce": "nonce",
    }
    claims.update(updates)
    return claims


def _device_claims(**updates: object) -> dict[str, object]:
    claims: dict[str, object] = {
        "version": 1,
        "tenant": DEVICE_BASE.tenant,
        "email_hash": DEVICE_BASE.email_hash,
        "nonce": "nonce",
        "issued_at": DEVICE_BASE.issued_at,
    }
    claims.update(updates)
    return claims


def _without(claims: dict[str, object], key: str) -> dict[str, object]:
    return {name: value for name, value in claims.items() if name != key}


def _use_csrf_vector(test_config, monkeypatch, vector: CsrfVector, *, now: int) -> None:
    test_config.auth.secret_key = vector.secret_key
    test_config.auth.private_key = vector.private_key
    monkeypatch.setattr(csrf.time, "time", lambda: now)


def _device_config(vector: DeviceVector, **overrides: object) -> AuthConfig:
    config = AuthConfig(
        secret_key=vector.secret_key,
        private_key=vector.private_key,
        login_device_cookie_max_age_seconds=vector.max_age,
    )
    for key, value in overrides.items():
        setattr(config, key, value)
    return config


def _device_subject(email_hash: str) -> LoginRateLimitSubject:
    return LoginRateLimitSubject(
        email_hash=email_hash, ip_hash=None, email_ip_hash=None, client_ip=None
    )


# --- tokens issued before the shared codec ------------------------------------


@pytest.mark.parametrize("vector", CSRF_VECTORS, ids=lambda vector: vector.id)
def test_csrf_token_issued_before_the_shared_codec_validates(
    test_config, monkeypatch, vector
):
    token = vector.token
    _use_csrf_vector(test_config, monkeypatch, vector, now=vector.expires - 30)

    assert validate_csrf_token(token, vector.cookie_token, token) is True
    # The token is bound to the auth cookie and to the double-submit cookie.
    assert validate_csrf_token(token, "another-access-token", token) is False
    assert validate_csrf_token(token, vector.cookie_token, None) is False
    assert validate_csrf_token(token, vector.cookie_token, token[:-1]) is False

    monkeypatch.setattr(csrf.time, "time", lambda: vector.expires)
    assert validate_csrf_token(token, vector.cookie_token, token) is True
    monkeypatch.setattr(csrf.time, "time", lambda: vector.expires + 1)
    assert validate_csrf_token(token, vector.cookie_token, token) is False

    monkeypatch.setattr(csrf.time, "time", lambda: vector.expires - 30)
    test_config.auth.secret_key = "another-secret-key-0123456789abcdef0123"
    test_config.auth.private_key = None
    assert validate_csrf_token(token, vector.cookie_token, token) is False


@pytest.mark.parametrize("vector", DEVICE_VECTORS, ids=lambda vector: vector.id)
def test_login_device_token_issued_before_the_shared_codec_validates(
    monkeypatch, vector
):
    token = vector.token
    config = _device_config(vector)
    subject = _device_subject(vector.email_hash)
    monkeypatch.setattr(rate_limit.time, "time", lambda: vector.issued_at)

    assert (
        validate_login_device_token(token, subject, config, vector.tenant)
        == vector.nonce_hash
    )
    # The token is bound to the tenant, the email hash and the signing secret.
    assert validate_login_device_token(token, subject, config, "another") is None
    assert (
        validate_login_device_token(
            token, _device_subject("f" * 64), config, vector.tenant
        )
        is None
    )
    other_secret = _device_config(
        vector, secret_key="another-secret-key-0123456789abcdef0123", private_key=None
    )
    assert (
        validate_login_device_token(token, subject, other_secret, vector.tenant) is None
    )

    monkeypatch.setattr(rate_limit.time, "time", lambda: vector.issued_at - 1)
    assert validate_login_device_token(token, subject, config, vector.tenant) is None
    monkeypatch.setattr(
        rate_limit.time, "time", lambda: vector.issued_at + vector.max_age
    )
    assert (
        validate_login_device_token(token, subject, config, vector.tenant)
        == vector.nonce_hash
    )
    monkeypatch.setattr(
        rate_limit.time, "time", lambda: vector.issued_at + vector.max_age + 1
    )
    assert validate_login_device_token(token, subject, config, vector.tenant) is None


# --- what the issuers write ------------------------------------------------------

# The tests above read the stored tokens. These two write them again: with the
# nonce and the clock of a stored token, an issuer must produce that token,
# character for character.
CSRF_NONCE_BYTES = 24
DEVICE_NONCE_BYTES = 32
# Not the default lifetime, so an issuer that ignores the setting writes
# another ``expires``.
CSRF_REISSUE_TTL_SECONDS = 61


def _stored_claims(token: str) -> dict[str, object]:
    encoded_payload = token.split(".", 1)[0]
    padded = encoded_payload + "=" * (-len(encoded_payload) % 4)
    return json.loads(base64.urlsafe_b64decode(padded))


def _stored_nonce_source(nonce: str, nbytes: int) -> SimpleNamespace:
    """Stand in for an issuer's ``secrets``: the stored nonce, for its size only."""
    # The stored nonce has the length of that many random bytes.
    assert len(nonce) == len(_b64url(bytes(nbytes)))

    def token_urlsafe(requested: int | None = None) -> str:
        assert requested == nbytes, "the issuer asks for another nonce size"
        return nonce

    return SimpleNamespace(token_urlsafe=token_urlsafe)


@pytest.mark.parametrize("vector", CSRF_VECTORS, ids=lambda vector: vector.id)
def test_csrf_issuer_writes_the_stored_token_again(test_config, monkeypatch, vector):
    claims = _stored_claims(vector.token)
    test_config.auth.csrf_token_ttl_seconds = CSRF_REISSUE_TTL_SECONDS
    issued_at = vector.expires - CSRF_REISSUE_TTL_SECONDS
    _use_csrf_vector(test_config, monkeypatch, vector, now=issued_at)
    # Replace the issuer's reference only, not the secrets module itself.
    monkeypatch.setattr(
        csrf, "secrets", _stored_nonce_source(claims["nonce"], CSRF_NONCE_BYTES)
    )

    assert csrf.issue_csrf_token(vector.cookie_token) == vector.token


@pytest.mark.parametrize("vector", DEVICE_VECTORS, ids=lambda vector: vector.id)
def test_login_device_issuer_writes_the_stored_token_again(monkeypatch, vector):
    claims = _stored_claims(vector.token)
    monkeypatch.setattr(rate_limit.time, "time", lambda: vector.issued_at)
    # Replace the issuer's reference only, not the secrets module itself.
    monkeypatch.setattr(
        rate_limit,
        "secrets",
        _stored_nonce_source(claims["nonce"], DEVICE_NONCE_BYTES),
    )

    issued = rate_limit.issue_login_device_token(
        _device_subject(vector.email_hash), _device_config(vector), vector.tenant
    )

    assert issued == vector.token


# --- tokens that must be rejected, never raised on -----------------------------

# Each CSRF row is sent as both the header token and the double-submit cookie,
# so the row reaches the signature check instead of failing the comparison of
# the two.
CSRF_REJECTED = [
    pytest.param("", id="empty"),
    pytest.param(".", id="separator-only"),
    pytest.param(CSRF_PAYLOAD + CSRF_SIGNATURE, id="missing-separator"),
    pytest.param(CSRF_BASE.token[:60], id="truncated-inside-payload"),
    pytest.param(CSRF_PAYLOAD + ".", id="empty-signature"),
    pytest.param("." + CSRF_SIGNATURE, id="empty-payload"),
    pytest.param(CSRF_BASE.token[:-1], id="truncated-signature"),
    pytest.param(CSRF_PAYLOAD[:-1] + "." + CSRF_SIGNATURE, id="truncated-payload"),
    pytest.param(CSRF_PAYLOAD + ".." + CSRF_SIGNATURE, id="doubled-separator"),
    pytest.param("." + CSRF_BASE.token, id="leading-separator"),
    pytest.param(CSRF_BASE.token + ".", id="trailing-separator"),
    pytest.param(CSRF_BASE.token + ".extra", id="extra-part-after"),
    pytest.param("extra." + CSRF_BASE.token, id="extra-part-before"),
    pytest.param(
        CSRF_PAYLOAD + "." + _flip_first(CSRF_SIGNATURE), id="wrong-signature"
    ),
    pytest.param(
        CSRF_PAYLOAD + "." + CSRF_VECTORS[4].token.rsplit(".", 1)[1],
        id="signature-of-another-token",
    ),
    pytest.param(
        _flip_first(CSRF_PAYLOAD) + "." + CSRF_SIGNATURE, id="altered-payload"
    ),
    pytest.param(
        CSRF_PAYLOAD + "." + _b64url(b"\x00" * 32), id="unsigned-zero-signature"
    ),
    pytest.param(CSRF_VECTORS[1].token, id="signed-with-another-secret"),
    pytest.param(DEVICE_BASE.token, id="login-device-token"),
    # An HS256 access token is signed with the same secret and the same hash.
    pytest.param(
        _signed(
            _b64url(b'{"alg":"HS256","typ":"JWT"}') + "." + _b64url(b'{"sub":"1"}'),
            _csrf_key(),
        ),
        id="hs256-jwt-of-the-same-secret",
    ),
    # Characters outside the base64url alphabet, in each part.
    pytest.param(
        _insert(CSRF_PAYLOAD, " ") + "." + CSRF_SIGNATURE, id="space-in-payload"
    ),
    pytest.param(
        _insert(CSRF_PAYLOAD, "\n") + "." + CSRF_SIGNATURE, id="newline-in-payload"
    ),
    pytest.param(
        _insert(CSRF_PAYLOAD, "!") + "." + CSRF_SIGNATURE, id="bang-in-payload"
    ),
    pytest.param(CSRF_PAYLOAD + "\n." + CSRF_SIGNATURE, id="newline-after-payload"),
    pytest.param(
        CSRF_PAYLOAD + "." + _insert(CSRF_SIGNATURE, " "), id="space-in-signature"
    ),
    pytest.param(
        CSRF_PAYLOAD + "." + _insert(CSRF_SIGNATURE, "   "), id="spaces-in-signature"
    ),
    pytest.param(
        CSRF_PAYLOAD + "." + _insert(CSRF_SIGNATURE, "\n"), id="newline-in-signature"
    ),
    pytest.param(
        CSRF_PAYLOAD + "." + _insert(CSRF_SIGNATURE, "!"), id="bang-in-signature"
    ),
    pytest.param(
        CSRF_PAYLOAD + "." + _insert(CSRF_SIGNATURE, "!!"), id="bangs-in-signature"
    ),
    pytest.param(CSRF_BASE.token + "\n", id="trailing-newline"),
    pytest.param(CSRF_BASE.token + "\n\n", id="trailing-newlines"),
    pytest.param(CSRF_BASE.token + " ", id="trailing-space"),
    pytest.param(" " + CSRF_BASE.token, id="leading-space"),
    pytest.param(CSRF_BASE.token + "==", id="excess-padding"),
    pytest.param(CSRF_BASE.token + "=garbage", id="data-after-padding"),
    pytest.param(
        _signed(_insert(CSRF_PAYLOAD, "! "), _csrf_key()),
        id="signed-payload-text-with-junk",
    ),
    # Non-ASCII text, in each part.
    pytest.param("\u00e9.\u00e9", id="non-ascii-only"),
    pytest.param(
        _insert(CSRF_PAYLOAD, "\u00e9") + "." + CSRF_SIGNATURE,
        id="non-ascii-in-payload",
    ),
    pytest.param(
        CSRF_PAYLOAD + "." + _insert(CSRF_SIGNATURE, "\u00e9"),
        id="non-ascii-in-signature",
    ),
    pytest.param(CSRF_BASE.token + "\u5024", id="non-ascii-suffix"),
    pytest.param(
        CSRF_BASE.token.replace("e", "\uff45", 1), id="fullwidth-lookalike"
    ),
    pytest.param(CSRF_BASE.token + "\ud800", id="lone-surrogate"),
    # Very long input.
    pytest.param("A" * 1_000_000, id="long-without-separator"),
    pytest.param("A" * 500_000 + "." + "A" * 500_000, id="long-with-separator"),
    pytest.param(_b64url(DEEP_JSON) + "." + CSRF_SIGNATURE, id="deep-json-unsigned"),
    # Correctly signed, but the claims are not the ones the issuer writes.
    pytest.param(_signed(DEEP_JSON, _csrf_key()), id="signed-deep-json"),
    pytest.param(_signed(b"not json", _csrf_key()), id="signed-not-json"),
    pytest.param(_signed(b"\xff\xfe\xfd", _csrf_key()), id="signed-invalid-utf8"),
    pytest.param(_signed(b"[]", _csrf_key()), id="signed-json-array"),
    pytest.param(_signed(b"null", _csrf_key()), id="signed-json-null"),
    pytest.param(_signed(b'"text"', _csrf_key()), id="signed-json-string"),
    pytest.param(_signed(b"1", _csrf_key()), id="signed-json-number"),
    pytest.param(_signed(b"", _csrf_key()), id="signed-empty-payload"),
    pytest.param(
        _signed(_json(_csrf_claims(cookie="0" * 64)), _csrf_key()),
        id="signed-other-cookie",
    ),
    pytest.param(
        _signed(_json(_without(_csrf_claims(), "cookie")), _csrf_key()),
        id="signed-without-cookie",
    ),
    pytest.param(
        _signed(_json(_without(_csrf_claims(), "expires")), _csrf_key()),
        id="signed-without-expires",
    ),
    pytest.param(
        _signed(_json(_csrf_claims(expires=CSRF_BASE.expires - 31)), _csrf_key()),
        id="signed-expired",
    ),
    pytest.param(
        _signed(_json(_csrf_claims(expires=str(CSRF_BASE.expires))), _csrf_key()),
        id="signed-expires-string",
    ),
    pytest.param(
        _signed(_json(_csrf_claims(expires=CSRF_BASE.expires + 0.5)), _csrf_key()),
        id="signed-expires-float",
    ),
    pytest.param(
        _signed(_json(_csrf_claims(expires=None)), _csrf_key()),
        id="signed-expires-null",
    ),
]


@pytest.mark.parametrize("token", CSRF_REJECTED)
def test_csrf_validator_rejects_without_raising(test_config, monkeypatch, token):
    _use_csrf_vector(test_config, monkeypatch, CSRF_BASE, now=CSRF_BASE.expires - 30)
    # Guard the table itself: the untouched token is valid under this setup.
    assert validate_csrf_token(CSRF_BASE.token, CSRF_BASE.cookie_token, CSRF_BASE.token)

    assert validate_csrf_token(token, CSRF_BASE.cookie_token, token) is False


@pytest.mark.parametrize(
    "csrf_cookie",
    [
        pytest.param(None, id="missing"),
        pytest.param("", id="empty"),
        pytest.param(CSRF_BASE.token[:-1], id="truncated"),
        pytest.param(CSRF_BASE.token + "=", id="padded-spelling"),
        pytest.param(CSRF_VECTORS[4].token, id="another-token"),
        pytest.param("\u00e9", id="non-ascii"),
        pytest.param(CSRF_BASE.token + "\u00e9", id="non-ascii-suffix"),
        pytest.param(CSRF_BASE.token + "\ud800", id="lone-surrogate"),
    ],
)
def test_csrf_validator_rejects_a_mismatched_double_submit_cookie(
    test_config, monkeypatch, csrf_cookie
):
    _use_csrf_vector(test_config, monkeypatch, CSRF_BASE, now=CSRF_BASE.expires - 30)

    assert (
        validate_csrf_token(CSRF_BASE.token, CSRF_BASE.cookie_token, csrf_cookie)
        is False
    )


def test_csrf_validator_rejects_an_auth_cookie_no_token_is_issued_for(
    test_config, monkeypatch
):
    _use_csrf_vector(test_config, monkeypatch, CSRF_BASE, now=CSRF_BASE.expires - 30)

    # A lone surrogate cannot arrive in an HTTP cookie and cannot be hashed.
    assert validate_csrf_token(CSRF_BASE.token, "\ud800", CSRF_BASE.token) is False


@pytest.mark.parametrize("token", [None, ""], ids=["none", "empty"])
def test_validators_reject_a_missing_token(test_config, monkeypatch, token):
    _use_csrf_vector(test_config, monkeypatch, CSRF_BASE, now=CSRF_BASE.expires - 30)
    monkeypatch.setattr(rate_limit.time, "time", lambda: DEVICE_BASE.issued_at)

    assert validate_csrf_token(token, CSRF_BASE.cookie_token, token) is False
    assert (
        validate_login_device_token(
            token,
            _device_subject(DEVICE_BASE.email_hash),
            _device_config(DEVICE_BASE),
            DEVICE_BASE.tenant,
        )
        is None
    )


# --- no key material ------------------------------------------------------------

# A configuration with neither ``secret_key`` nor ``private_key`` cannot verify
# a CSRF token. That is an error of the configuration. It is raised for every
# token that reaches the key, well formed or not: it must not turn into an
# ordinary rejection for a malformed token.
CSRF_NO_KEY_ERROR = "CSRF protection requires configured authentication key material"

# (header token, double-submit cookie): ASCII text, the same in both places.
CSRF_RAISES_WITHOUT_KEY_MATERIAL = [
    pytest.param(CSRF_BASE.token, CSRF_BASE.token, id="well-formed"),
    pytest.param(
        CSRF_PAYLOAD + "." + _flip_first(CSRF_SIGNATURE),
        CSRF_PAYLOAD + "." + _flip_first(CSRF_SIGNATURE),
        id="wrong-signature",
    ),
    pytest.param(
        CSRF_PAYLOAD + "." + _insert(CSRF_SIGNATURE, "!"),
        CSRF_PAYLOAD + "." + _insert(CSRF_SIGNATURE, "!"),
        id="malformed-signature",
    ),
    pytest.param(
        _insert(CSRF_PAYLOAD, " ") + "." + CSRF_SIGNATURE,
        _insert(CSRF_PAYLOAD, " ") + "." + CSRF_SIGNATURE,
        id="malformed-payload",
    ),
    pytest.param(CSRF_BASE.token + "=", CSRF_BASE.token + "=", id="padded-spelling"),
    pytest.param(".", ".", id="separator-only"),
    pytest.param(
        _b64url(DEEP_JSON) + "." + CSRF_SIGNATURE,
        _b64url(DEEP_JSON) + "." + CSRF_SIGNATURE,
        id="deeply-nested-json",
    ),
]


@pytest.mark.parametrize(("token", "csrf_cookie"), CSRF_RAISES_WITHOUT_KEY_MATERIAL)
def test_csrf_validator_raises_without_key_material_whatever_the_token(
    test_config, monkeypatch, token, csrf_cookie
):
    _use_csrf_vector(test_config, monkeypatch, CSRF_BASE, now=CSRF_BASE.expires - 30)
    test_config.auth.secret_key = None
    test_config.auth.private_key = None

    with pytest.raises(RuntimeError, match=CSRF_NO_KEY_ERROR):
        validate_csrf_token(token, CSRF_BASE.cookie_token, csrf_cookie)


@pytest.mark.parametrize(
    ("token", "csrf_cookie"),
    [
        pytest.param(None, None, id="no-token"),
        pytest.param("", "", id="empty-token"),
        pytest.param(
            CSRF_PAYLOAD + CSRF_SIGNATURE,
            CSRF_PAYLOAD + CSRF_SIGNATURE,
            id="missing-separator",
        ),
        pytest.param(CSRF_BASE.token, None, id="no-csrf-cookie"),
        pytest.param(CSRF_BASE.token, "", id="empty-csrf-cookie"),
        pytest.param(CSRF_BASE.token, CSRF_BASE.token[:-1], id="different-csrf-cookie"),
        pytest.param(
            CSRF_BASE.token + "\u00e9", CSRF_BASE.token + "\u00e9", id="non-ascii"
        ),
        pytest.param("\u00e9.\u00e9", "\u00e9.\u00e9", id="non-ascii-only"),
        pytest.param(CSRF_BASE.token, "\u00e9", id="non-ascii-cookie"),
        pytest.param(
            CSRF_BASE.token + "\u00e9", CSRF_BASE.token, id="non-ascii-header-token"
        ),
    ],
)
def test_csrf_validator_without_key_material_rejects_what_needs_no_key(
    test_config, monkeypatch, token, csrf_cookie
):
    """What can be decided without the key is decided before the key is read."""
    _use_csrf_vector(test_config, monkeypatch, CSRF_BASE, now=CSRF_BASE.expires - 30)
    test_config.auth.secret_key = None
    test_config.auth.private_key = None

    assert validate_csrf_token(token, CSRF_BASE.cookie_token, csrf_cookie) is False


def test_csrf_issuer_raises_without_key_material(test_config, monkeypatch):
    _use_csrf_vector(test_config, monkeypatch, CSRF_BASE, now=CSRF_BASE.expires - 30)
    test_config.auth.secret_key = None
    test_config.auth.private_key = None

    with pytest.raises(RuntimeError, match=CSRF_NO_KEY_ERROR):
        csrf.issue_csrf_token(CSRF_BASE.cookie_token)


# --- key material that cannot be encoded ----------------------------------------

# A lone surrogate cannot be encoded as UTF-8, so this secret signs no token.
UNENCODABLE_SECRET = "\ud800" * 40


def test_login_device_validator_gives_none_for_key_material_that_cannot_be_encoded(
    monkeypatch,
):
    config = _device_config(DEVICE_BASE, secret_key=UNENCODABLE_SECRET)
    subject = _device_subject(DEVICE_BASE.email_hash)
    monkeypatch.setattr(rate_limit.time, "time", lambda: DEVICE_BASE.issued_at)
    # Guard the setup: the signing key of this configuration cannot be derived.
    with pytest.raises(UnicodeEncodeError):
        rate_limit._login_device_signing_key(config)

    for token in (
        DEVICE_BASE.token,
        DEVICE_PAYLOAD + "." + _flip_first(DEVICE_SIGNATURE),
        "AAAA.AAAA",
        _insert(DEVICE_PAYLOAD, "!") + "." + DEVICE_SIGNATURE,
    ):
        assert (
            validate_login_device_token(token, subject, config, DEVICE_BASE.tenant)
            is None
        )


DEVICE_NO_KEY_ERROR = (
    "Login device cookies require configured authentication key material"
)


def test_login_device_validator_raises_without_key_material_only_when_both_parts_decode(
    monkeypatch,
):
    """Only key material that cannot be encoded gives ``None``; a missing key is raised."""
    config = _device_config(DEVICE_BASE, secret_key=None, private_key=None)
    subject = _device_subject(DEVICE_BASE.email_hash)
    monkeypatch.setattr(rate_limit.time, "time", lambda: DEVICE_BASE.issued_at)

    for token in (
        DEVICE_BASE.token,
        DEVICE_PAYLOAD + "." + _flip_first(DEVICE_SIGNATURE),
        "AAAA.AAAA",
    ):
        with pytest.raises(RuntimeError, match=DEVICE_NO_KEY_ERROR):
            validate_login_device_token(token, subject, config, DEVICE_BASE.tenant)
    malformed = _insert(DEVICE_PAYLOAD, "!") + "." + DEVICE_SIGNATURE
    assert (
        validate_login_device_token(malformed, subject, config, DEVICE_BASE.tenant)
        is None
    )


def test_csrf_validator_raises_for_key_material_that_cannot_be_encoded(
    test_config, monkeypatch
):
    _use_csrf_vector(test_config, monkeypatch, CSRF_BASE, now=CSRF_BASE.expires - 30)
    test_config.auth.secret_key = UNENCODABLE_SECRET

    # As without key material: every token that reaches the key raises.
    for token in (
        CSRF_BASE.token,
        CSRF_PAYLOAD + "." + _insert(CSRF_SIGNATURE, "!"),
    ):
        with pytest.raises(UnicodeEncodeError):
            validate_csrf_token(token, CSRF_BASE.cookie_token, token)
    # What needs no key is rejected before the key is read.
    assert (
        validate_csrf_token(
            CSRF_BASE.token, CSRF_BASE.cookie_token, CSRF_BASE.token[:-1]
        )
        is False
    )
    assert (
        validate_csrf_token(
            CSRF_BASE.token + "\u00e9",
            CSRF_BASE.cookie_token,
            CSRF_BASE.token + "\u00e9",
        )
        is False
    )


# --- the signature is checked before the payload is read ------------------------


def test_validators_parse_no_payload_whose_signature_does_not_verify(
    test_config, monkeypatch
):
    from fast_domain.auth import _signed_token

    _use_csrf_vector(test_config, monkeypatch, CSRF_BASE, now=CSRF_BASE.expires - 30)
    monkeypatch.setattr(rate_limit.time, "time", lambda: DEVICE_BASE.issued_at)
    subject = _device_subject(DEVICE_BASE.email_hash)
    config = _device_config(DEVICE_BASE)
    parsed = []

    def loads(data):
        parsed.append(data)
        return json.loads(data)

    # Replace the codec's reference only, not json.loads for the whole process.
    monkeypatch.setattr(
        _signed_token, "json", SimpleNamespace(loads=loads, dumps=json.dumps)
    )

    for token in (
        CSRF_PAYLOAD + "." + _flip_first(CSRF_SIGNATURE),
        CSRF_PAYLOAD + "." + _b64url(b"\x00" * 32),
        CSRF_PAYLOAD + "." + _b64url(b"\x00" * 5),
        _b64url(DEEP_JSON) + "." + CSRF_SIGNATURE,
        _signed(_json(_csrf_claims()), _csrf_key(SECRET_B)),
        DEVICE_BASE.token,
    ):
        assert validate_csrf_token(token, CSRF_BASE.cookie_token, token) is False
    for token in (
        DEVICE_PAYLOAD + "." + _flip_first(DEVICE_SIGNATURE),
        DEVICE_PAYLOAD + "." + _b64url(b"\x00" * 32),
        DEVICE_PAYLOAD + "." + _b64url(b"\x00" * 5),
        _b64url(DEEP_JSON) + "." + DEVICE_SIGNATURE,
        _signed(_json(_device_claims()), _device_key(SECRET_B)),
        CSRF_BASE.token,
    ):
        assert (
            validate_login_device_token(token, subject, config, DEVICE_BASE.tenant)
            is None
        )
    assert parsed == []

    # Guard the hook itself: a correctly signed token of each kind is parsed.
    assert validate_csrf_token(CSRF_BASE.token, CSRF_BASE.cookie_token, CSRF_BASE.token)
    assert (
        validate_login_device_token(
            DEVICE_BASE.token, subject, config, DEVICE_BASE.tenant
        )
        == DEVICE_BASE.nonce_hash
    )
    assert len(parsed) == 2


DEVICE_REJECTED = [
    pytest.param(".", id="separator-only"),
    pytest.param(DEVICE_PAYLOAD + DEVICE_SIGNATURE, id="missing-separator"),
    pytest.param(DEVICE_BASE.token[:60], id="truncated-inside-payload"),
    pytest.param(DEVICE_PAYLOAD + ".", id="empty-signature"),
    pytest.param("." + DEVICE_SIGNATURE, id="empty-payload"),
    pytest.param(DEVICE_BASE.token[:-1], id="truncated-signature"),
    pytest.param(
        DEVICE_PAYLOAD[:-1] + "." + DEVICE_SIGNATURE, id="truncated-payload"
    ),
    pytest.param(DEVICE_PAYLOAD + ".." + DEVICE_SIGNATURE, id="doubled-separator"),
    pytest.param("." + DEVICE_BASE.token, id="leading-separator"),
    pytest.param(DEVICE_BASE.token + ".", id="trailing-separator"),
    pytest.param(DEVICE_BASE.token + ".extra", id="extra-part-after"),
    pytest.param("extra." + DEVICE_BASE.token, id="extra-part-before"),
    pytest.param(
        DEVICE_PAYLOAD + "." + _flip_first(DEVICE_SIGNATURE), id="wrong-signature"
    ),
    pytest.param(
        DEVICE_PAYLOAD + "." + DEVICE_VECTORS[1].token.split(".", 1)[1],
        id="signature-of-another-token",
    ),
    pytest.param(
        _flip_first(DEVICE_PAYLOAD) + "." + DEVICE_SIGNATURE, id="altered-payload"
    ),
    pytest.param(
        DEVICE_PAYLOAD + "." + _b64url(b"\x00" * 32), id="unsigned-zero-signature"
    ),
    pytest.param(DEVICE_VECTORS[2].token, id="signed-with-another-secret"),
    pytest.param(DEVICE_VECTORS[1].token, id="token-of-another-tenant"),
    pytest.param(CSRF_BASE.token, id="csrf-token"),
    pytest.param(
        _signed(DEVICE_PAYLOAD, _csrf_key()), id="signed-with-the-csrf-key"
    ),
    # Characters outside the base64url alphabet, in each part.
    pytest.param(
        _insert(DEVICE_PAYLOAD, " ") + "." + DEVICE_SIGNATURE, id="space-in-payload"
    ),
    pytest.param(
        _insert(DEVICE_PAYLOAD, "\n") + "." + DEVICE_SIGNATURE,
        id="newline-in-payload",
    ),
    pytest.param(
        _insert(DEVICE_PAYLOAD, "!") + "." + DEVICE_SIGNATURE, id="bang-in-payload"
    ),
    pytest.param(
        DEVICE_PAYLOAD + "\n." + DEVICE_SIGNATURE, id="newline-after-payload"
    ),
    pytest.param(
        DEVICE_PAYLOAD + "." + _insert(DEVICE_SIGNATURE, " "), id="space-in-signature"
    ),
    pytest.param(
        DEVICE_PAYLOAD + "." + _insert(DEVICE_SIGNATURE, "   "),
        id="spaces-in-signature",
    ),
    pytest.param(
        DEVICE_PAYLOAD + "." + _insert(DEVICE_SIGNATURE, "\n"),
        id="newline-in-signature",
    ),
    pytest.param(
        DEVICE_PAYLOAD + "." + _insert(DEVICE_SIGNATURE, "!"), id="bang-in-signature"
    ),
    pytest.param(
        DEVICE_PAYLOAD + "." + _insert(DEVICE_SIGNATURE, "!!"),
        id="bangs-in-signature",
    ),
    pytest.param(DEVICE_BASE.token + "\n", id="trailing-newline"),
    pytest.param(DEVICE_BASE.token + "\n\n", id="trailing-newlines"),
    pytest.param(DEVICE_BASE.token + " ", id="trailing-space"),
    pytest.param(" " + DEVICE_BASE.token, id="leading-space"),
    pytest.param(DEVICE_BASE.token + "==", id="excess-padding"),
    pytest.param(DEVICE_BASE.token + "=garbage", id="data-after-padding"),
    pytest.param(
        _signed(_insert(DEVICE_PAYLOAD, "! "), _device_key()),
        id="signed-payload-text-with-junk",
    ),
    # Non-ASCII text, in each part.
    pytest.param("\u00e9.\u00e9", id="non-ascii-only"),
    pytest.param(
        _insert(DEVICE_PAYLOAD, "\u00e9") + "." + DEVICE_SIGNATURE,
        id="non-ascii-in-payload",
    ),
    pytest.param(
        DEVICE_PAYLOAD + "." + _insert(DEVICE_SIGNATURE, "\u00e9"),
        id="non-ascii-in-signature",
    ),
    pytest.param(DEVICE_BASE.token + "\u5024", id="non-ascii-suffix"),
    pytest.param(
        DEVICE_BASE.token.replace("e", "\uff45", 1), id="fullwidth-lookalike"
    ),
    pytest.param(DEVICE_BASE.token + "\ud800", id="lone-surrogate"),
    # Very long input.
    pytest.param("A" * 1_000_000, id="long-without-separator"),
    pytest.param("A" * 500_000 + "." + "A" * 500_000, id="long-with-separator"),
    pytest.param(
        _b64url(DEEP_JSON) + "." + DEVICE_SIGNATURE, id="deep-json-unsigned"
    ),
    # Correctly signed, but the claims are not the ones the issuer writes.
    pytest.param(_signed(DEEP_JSON, _device_key()), id="signed-deep-json"),
    pytest.param(_signed(b"not json", _device_key()), id="signed-not-json"),
    pytest.param(_signed(b"\xff\xfe\xfd", _device_key()), id="signed-invalid-utf8"),
    pytest.param(_signed(b"[]", _device_key()), id="signed-json-array"),
    pytest.param(_signed(b"null", _device_key()), id="signed-json-null"),
    pytest.param(_signed(b'"text"', _device_key()), id="signed-json-string"),
    pytest.param(_signed(b"1", _device_key()), id="signed-json-number"),
    pytest.param(_signed(b"", _device_key()), id="signed-empty-payload"),
    pytest.param(
        _signed(_json(_device_claims(version=2)), _device_key()),
        id="signed-version-2",
    ),
    pytest.param(
        _signed(_json(_device_claims(version=True)), _device_key()),
        id="signed-version-bool",
    ),
    pytest.param(
        _signed(_json(_device_claims(version=1.0)), _device_key()),
        id="signed-version-float",
    ),
    pytest.param(
        _signed(_json(_without(_device_claims(), "version")), _device_key()),
        id="signed-without-version",
    ),
    pytest.param(
        _signed(_json(_device_claims(tenant="another")), _device_key()),
        id="signed-other-tenant",
    ),
    pytest.param(
        _signed(_json(_device_claims(email_hash="f" * 64)), _device_key()),
        id="signed-other-email-hash",
    ),
    pytest.param(
        _signed(_json(_device_claims(nonce="")), _device_key()),
        id="signed-empty-nonce",
    ),
    pytest.param(
        _signed(_json(_device_claims(nonce=7)), _device_key()),
        id="signed-nonce-number",
    ),
    pytest.param(
        _signed(_json(_without(_device_claims(), "nonce")), _device_key()),
        id="signed-without-nonce",
    ),
    pytest.param(
        _signed(_json(_device_claims(nonce="\ud800")), _device_key()),
        id="signed-nonce-lone-surrogate",
    ),
    pytest.param(
        _signed(
            _json(_device_claims(issued_at=DEVICE_BASE.issued_at + 1)), _device_key()
        ),
        id="signed-issued-in-the-future",
    ),
    pytest.param(
        _signed(
            _json(
                _device_claims(
                    issued_at=DEVICE_BASE.issued_at - DEVICE_BASE.max_age - 1
                )
            ),
            _device_key(),
        ),
        id="signed-expired",
    ),
    pytest.param(
        _signed(_json(_device_claims(issued_at=True)), _device_key()),
        id="signed-issued-at-bool",
    ),
    pytest.param(
        _signed(
            _json(_device_claims(issued_at=float(DEVICE_BASE.issued_at))),
            _device_key(),
        ),
        id="signed-issued-at-float",
    ),
    pytest.param(
        _signed(
            _json(_device_claims(issued_at=str(DEVICE_BASE.issued_at))), _device_key()
        ),
        id="signed-issued-at-string",
    ),
    pytest.param(
        _signed(_json(_without(_device_claims(), "issued_at")), _device_key()),
        id="signed-without-issued-at",
    ),
]


@pytest.mark.parametrize("token", DEVICE_REJECTED)
def test_login_device_validator_rejects_without_raising(monkeypatch, token):
    config = _device_config(DEVICE_BASE)
    subject = _device_subject(DEVICE_BASE.email_hash)
    monkeypatch.setattr(rate_limit.time, "time", lambda: DEVICE_BASE.issued_at)
    # Guard the table itself: the untouched token is valid under this setup.
    assert (
        validate_login_device_token(
            DEVICE_BASE.token, subject, config, DEVICE_BASE.tenant
        )
        == DEVICE_BASE.nonce_hash
    )

    assert (
        validate_login_device_token(token, subject, config, DEVICE_BASE.tenant) is None
    )


def test_signed_claim_helpers_build_tokens_the_validators_accept(
    test_config, monkeypatch
):
    """The hand-built signer of this module matches the issuers' algorithm.

    Without this check a "signed-..." row could be rejected for its signature
    and pass for the wrong reason.
    """
    _use_csrf_vector(test_config, monkeypatch, CSRF_BASE, now=CSRF_BASE.expires - 30)
    monkeypatch.setattr(rate_limit.time, "time", lambda: DEVICE_BASE.issued_at)

    csrf_token = _signed(_json(_csrf_claims()), _csrf_key())
    assert validate_csrf_token(csrf_token, CSRF_BASE.cookie_token, csrf_token) is True
    assert _signed(CSRF_PAYLOAD, _csrf_key()) == CSRF_BASE.token

    device_token = _signed(_json(_device_claims()), _device_key())
    assert validate_login_device_token(
        device_token,
        _device_subject(DEVICE_BASE.email_hash),
        _device_config(DEVICE_BASE),
        DEVICE_BASE.tenant,
    ) == hashlib.sha256(b"nonce").hexdigest()
    assert _signed(DEVICE_PAYLOAD, _device_key()) == DEVICE_BASE.token
