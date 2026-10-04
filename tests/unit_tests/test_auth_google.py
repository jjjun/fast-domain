"""Unit tests for Google ID token verification."""

import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from fast_domain.auth.config import AuthConfig
from fast_domain.auth.google import (
    GOOGLE_DOMAIN_NOT_ALLOWED,
    GOOGLE_EMAIL_NOT_VERIFIED,
    GOOGLE_ID_TOKEN_INVALID,
    GOOGLE_JWKS_UNAVAILABLE,
    GoogleIdentityError,
    _reset_google_jwks_cache,
    verify_google_id_token,
)

CLIENT_ID = "google-client-id"
KEY_ID = "google-key-1"
PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC_JWK = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(PRIVATE_KEY.public_key()))
PUBLIC_JWK["kid"] = KEY_ID


@pytest.fixture(autouse=True)
def reset_jwks_cache():
    _reset_google_jwks_cache()
    yield
    _reset_google_jwks_cache()


@pytest.fixture
def auth_config():
    return AuthConfig(
        google_client_id=CLIENT_ID,
        google_jwks_url="https://example.test/google-jwks",
    )


@pytest.fixture
def stub_jwks(monkeypatch):
    calls = 0

    async def fetch(_url):
        nonlocal calls
        calls += 1
        return {"keys": [PUBLIC_JWK]}

    monkeypatch.setattr("fast_domain.auth.google._fetch_google_jwks", fetch)
    return lambda: calls


def make_claims(**overrides):
    now = datetime.now(timezone.utc)
    claims = {
        "sub": "google-subject",
        "email": "User@Example.com",
        "email_verified": True,
        "aud": CLIENT_ID,
        "iss": "https://accounts.google.com",
        "iat": now,
        "exp": now + timedelta(minutes=5),
        "hd": "example.com",
        "name": "Example User",
        "picture": "https://example.com/avatar.png",
    }
    claims.update(overrides)
    return claims


def make_token(*, claims=None, algorithm="RS256", kid=KEY_ID, key=PRIVATE_KEY):
    return jwt.encode(
        claims or make_claims(),
        key,
        algorithm=algorithm,
        headers={"kid": kid},
    )


async def test_valid_token_returns_google_identity(auth_config, stub_jwks):
    identity = await verify_google_id_token(
        make_token(),
        auth_config=auth_config,
    )

    assert identity.subject == "google-subject"
    assert identity.email == "User@Example.com"
    assert identity.email_verified is True
    assert identity.hd == "example.com"
    assert identity.name == "Example User"
    assert identity.picture == "https://example.com/avatar.png"
    assert stub_jwks() == 1


async def test_client_id_override_controls_audience_validation(
    auth_config,
    stub_jwks,
):
    profile_client_id = "profile-client-id"

    identity = await verify_google_id_token(
        make_token(claims=make_claims(aud=profile_client_id)),
        auth_config=auth_config,
        client_id=profile_client_id,
    )

    assert identity.subject == "google-subject"


@pytest.mark.parametrize(
    ("claim", "value"),
    [
        ("aud", "wrong-client"),
        ("iss", "https://example.com"),
        ("exp", datetime.now(timezone.utc) - timedelta(minutes=5)),
    ],
)
async def test_invalid_standard_claims_are_rejected(
    auth_config,
    stub_jwks,
    claim,
    value,
):
    with pytest.raises(GoogleIdentityError, match=GOOGLE_ID_TOKEN_INVALID):
        await verify_google_id_token(
            make_token(claims=make_claims(**{claim: value})),
            auth_config=auth_config,
        )


async def test_none_and_hs256_algorithms_are_rejected(auth_config, stub_jwks):
    none_token = jwt.encode(
        make_claims(),
        key="",
        algorithm="none",
        headers={"kid": KEY_ID},
    )
    hs_token = make_token(
        algorithm="HS256",
        key="shared-secret-with-at-least-32-bytes",
    )

    for token in (none_token, hs_token):
        with pytest.raises(GoogleIdentityError, match=GOOGLE_ID_TOKEN_INVALID):
            await verify_google_id_token(token, auth_config=auth_config)

    assert stub_jwks() == 0


@pytest.mark.parametrize("email_verified", [False, None])
async def test_unverified_or_missing_email_verification_is_rejected(
    auth_config,
    stub_jwks,
    email_verified,
):
    claims = make_claims()
    if email_verified is None:
        claims.pop("email_verified")
    else:
        claims["email_verified"] = email_verified

    with pytest.raises(GoogleIdentityError, match=GOOGLE_EMAIL_NOT_VERIFIED):
        await verify_google_id_token(make_token(claims=claims), auth_config=auth_config)


async def test_disallowed_hosted_domain_is_rejected(auth_config, stub_jwks):
    auth_config.google_allowed_domains = ["allowed.example"]

    with pytest.raises(GoogleIdentityError, match=GOOGLE_DOMAIN_NOT_ALLOWED):
        await verify_google_id_token(make_token(), auth_config=auth_config)


@pytest.mark.parametrize("token_nonce", [None, "wrong-nonce"])
async def test_required_nonce_must_be_present_and_match(
    auth_config,
    stub_jwks,
    token_nonce,
):
    claims = make_claims()
    if token_nonce is not None:
        claims["nonce"] = token_nonce

    with pytest.raises(GoogleIdentityError, match=GOOGLE_ID_TOKEN_INVALID):
        await verify_google_id_token(
            make_token(claims=claims),
            auth_config=auth_config,
            expected_nonce="expected-nonce",
        )


async def test_configured_nonce_requirement_requires_expected_nonce(
    auth_config,
    stub_jwks,
):
    auth_config.google_require_nonce = True

    with pytest.raises(GoogleIdentityError, match=GOOGLE_ID_TOKEN_INVALID):
        await verify_google_id_token(make_token(), auth_config=auth_config)


async def test_profile_nonce_requirement_overrides_global_setting(
    auth_config,
    stub_jwks,
):
    auth_config.google_require_nonce = False

    with pytest.raises(GoogleIdentityError, match=GOOGLE_ID_TOKEN_INVALID):
        await verify_google_id_token(
            make_token(),
            auth_config=auth_config,
            require_nonce=True,
        )


async def test_unknown_kid_refresh_is_rate_limited(auth_config, monkeypatch):
    calls = 0

    async def fetch(_url):
        nonlocal calls
        calls += 1
        return {"keys": [PUBLIC_JWK]}

    monkeypatch.setattr("fast_domain.auth.google._fetch_google_jwks", fetch)
    await verify_google_id_token(make_token(), auth_config=auth_config)
    unknown_token = make_token(kid="unknown-key")

    for _ in range(2):
        with pytest.raises(GoogleIdentityError, match=GOOGLE_ID_TOKEN_INVALID):
            await verify_google_id_token(unknown_token, auth_config=auth_config)

    assert calls == 2


async def test_concurrent_verification_uses_single_jwks_fetch(auth_config, monkeypatch):
    calls = 0

    async def fetch(_url):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0)
        return {"keys": [PUBLIC_JWK]}

    monkeypatch.setattr("fast_domain.auth.google._fetch_google_jwks", fetch)
    token = make_token()

    identities = await asyncio.gather(
        *[
            verify_google_id_token(token, auth_config=auth_config)
            for _ in range(10)
        ]
    )

    assert {identity.subject for identity in identities} == {"google-subject"}
    assert calls == 1


async def test_jwks_transport_failure_is_reported_as_unavailable(
    auth_config,
    monkeypatch,
):
    async def fetch(_url):
        raise httpx.ConnectError("Google JWKS unavailable")

    monkeypatch.setattr("fast_domain.auth.google._fetch_google_jwks", fetch)

    with pytest.raises(GoogleIdentityError, match=GOOGLE_JWKS_UNAVAILABLE):
        await verify_google_id_token(make_token(), auth_config=auth_config)


@pytest.mark.parametrize("payload", [{}, {"keys": []}, "invalid"])
async def test_invalid_jwks_payload_is_reported_as_unavailable(
    auth_config,
    monkeypatch,
    payload,
):
    async def fetch(_url):
        return payload

    monkeypatch.setattr("fast_domain.auth.google._fetch_google_jwks", fetch)

    with pytest.raises(GoogleIdentityError, match=GOOGLE_JWKS_UNAVAILABLE):
        await verify_google_id_token(make_token(), auth_config=auth_config)
