from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
import pytest

from fast_domain.auth.jwt import (
    TOKEN_IAT_FUTURE_LEEWAY_SECONDS,
    FastDomainJWTStrategy,
    build_token_expiration_metadata,
    is_token_recently_issued,
    public_key_to_jwk,
)

TEST_SECRET = "test-secret-key-for-jwt-tests-32-bytes"


class _FakeUser:
    id = 1
    role = "admin"


class _FakeUserManager:
    def parse_id(self, value: str) -> int:
        return int(value)

    async def get(self, user_id: int) -> _FakeUser:
        user = _FakeUser()
        user.id = user_id
        return user


class _FakeVersionedUser:
    def __init__(self, id: int, token_version: str):
        self.id = id
        self.token_version = token_version


class _FakeVersionedUserManager:
    def __init__(self, user: _FakeVersionedUser):
        self._user = user

    def parse_id(self, value: str) -> int:
        return int(value)

    async def get(self, user_id: int) -> _FakeVersionedUser:
        return self._user


async def test_jwt_strategy_writes_configured_claims():
    strategy = FastDomainJWTStrategy(
        secret=TEST_SECRET,
        lifetime_seconds=1800,
        token_audience="mine-dashboard",
        algorithm="HS256",
        issuer="mine-api",
        include_iat=True,
        include_role=True,
        key_id="test-key",
    )

    token = await strategy.write_token(_FakeUser())

    header = jwt.get_unverified_header(token)
    payload = jwt.decode(
        token,
        TEST_SECRET,
        algorithms=["HS256"],
        audience="mine-dashboard",
        issuer="mine-api",
    )

    assert header["kid"] == "test-key"
    assert payload["sub"] == "1"
    assert payload["aud"] == "mine-dashboard"
    assert payload["iss"] == "mine-api"
    assert payload["role"] == "admin"
    assert "iat" in payload
    assert "exp" in payload


async def test_jwt_strategy_rejects_wrong_audience():
    strategy = FastDomainJWTStrategy(
        secret=TEST_SECRET,
        lifetime_seconds=1800,
        token_audience="expected-audience",
        algorithm="HS256",
    )
    token = jwt.encode(
        {
            "sub": "1",
            "aud": "wrong-audience",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=30),
        },
        TEST_SECRET,
        algorithm="HS256",
    )

    user = await strategy.read_token(token, _FakeUserManager())

    assert user is None


async def test_jwt_strategy_rejects_expired_token():
    strategy = FastDomainJWTStrategy(
        secret=TEST_SECRET,
        lifetime_seconds=1800,
        token_audience="expected-audience",
        algorithm="HS256",
    )
    token = jwt.encode(
        {
            "sub": "1",
            "aud": "expected-audience",
            "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
        },
        TEST_SECRET,
        algorithm="HS256",
    )

    user = await strategy.read_token(token, _FakeUserManager())

    assert user is None


def test_public_key_to_jwk_omits_private_material():
    public_key = """-----BEGIN PUBLIC KEY-----
MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAwvYx7CXfvr/Rl7aMHy0V
owMC+Bu54khRj7u9ZxcDuBPZg1hRS7rw5kbM3HtySgypuw8FfUBe4Tyt4rDcfmNw
Slo70mA91ACxdNVFgpg3mEFkpFRTV4d8/tcXYI9UYFbErXBykhzG13j7ftKfuDA5
R8dvptYAr6HfkgIvCLDlPa2l5j/1XL01BY97EGydrBo5Rjh9diZ00h3nU4B7s/Tb
HY7MNNwe50knz24OSi+NhJxgzTg3SGx/Nd5RzYgoGSi+eXLmV6Ux6hzRBJJ1XYbt
Z4Z22IUCkfpS8TvdNm0mlTD0b7PE0NODrtt2vv/jkP7XoU0/EJZseGG6WUrMkp7p
3wIDAQAB
-----END PUBLIC KEY-----"""

    jwk = public_key_to_jwk(public_key, algorithm="RS256", key_id="test-key")

    assert jwk["kty"] == "RSA"
    assert jwk["use"] == "sig"
    assert jwk["alg"] == "RS256"
    assert jwk["kid"] == "test-key"
    assert "n" in jwk
    assert "e" in jwk
    assert "d" not in jwk


def test_public_key_to_jwk_rejects_private_key_material(rsa_key_pair):
    """Regression test for issue #381: a private key PEM passed as public_key
    (e.g. config.auth.private_key/public_key swapped or set to the same
    value) must not be convertible to a JWK, since the JWKS route returns
    this dict verbatim to anonymous clients."""
    private_pem, _public_pem = rsa_key_pair

    with pytest.raises(ValueError, match="private key"):
        public_key_to_jwk(private_pem, algorithm="RS256", key_id="test-key")


async def test_jwt_strategy_writes_token_with_matching_expiration_metadata():
    strategy = FastDomainJWTStrategy(
        secret=TEST_SECRET,
        lifetime_seconds=1800,
        token_audience="mine-dashboard",
        algorithm="HS256",
    )

    token, metadata = await strategy.write_token_with_metadata(_FakeUser())
    payload = jwt.decode(
        token,
        TEST_SECRET,
        algorithms=["HS256"],
        audience="mine-dashboard",
    )

    assert metadata["expires_at"] == build_token_expiration_metadata(payload["exp"])["expires_at"]
    assert metadata["expires_in"] <= 1800
    assert metadata["expires_in"] > 0


async def test_jwt_strategy_writes_token_version_claim():
    strategy = FastDomainJWTStrategy(
        secret=TEST_SECRET,
        lifetime_seconds=1800,
        token_audience="mine-dashboard",
        algorithm="HS256",
    )
    user = _FakeVersionedUser(id=1, token_version="v1")

    token = await strategy.write_token(user)

    payload = jwt.decode(token, TEST_SECRET, algorithms=["HS256"], audience="mine-dashboard")
    assert payload["token_version"] == "v1"


async def test_jwt_strategy_accepts_matching_token_version():
    strategy = FastDomainJWTStrategy(
        secret=TEST_SECRET,
        lifetime_seconds=1800,
        token_audience="mine-dashboard",
        algorithm="HS256",
    )
    user = _FakeVersionedUser(id=1, token_version="v1")
    token = await strategy.write_token(user)

    result = await strategy.read_token(token, _FakeVersionedUserManager(user))

    assert result is user


async def test_jwt_strategy_rejects_stale_token_version():
    """Regression test for issue #387: a token minted for a deleted user must not
    authenticate as whichever account later reuses the same row/id, because that
    new account's ``token_version`` no longer matches the old token's claim."""
    strategy = FastDomainJWTStrategy(
        secret=TEST_SECRET,
        lifetime_seconds=1800,
        token_audience="mine-dashboard",
        algorithm="HS256",
    )
    deleted_user = _FakeVersionedUser(id=2, token_version="old-version")
    token = await strategy.write_token(deleted_user)

    replacement_user = _FakeVersionedUser(id=2, token_version="new-version")
    result = await strategy.read_token(token, _FakeVersionedUserManager(replacement_user))

    assert result is None


async def test_jwt_strategy_rejects_token_missing_version_claim():
    strategy = FastDomainJWTStrategy(
        secret=TEST_SECRET,
        lifetime_seconds=1800,
        token_audience="expected-audience",
        algorithm="HS256",
    )
    token = jwt.encode(
        {
            "sub": "1",
            "aud": "expected-audience",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=30),
        },
        TEST_SECRET,
        algorithm="HS256",
    )
    user = _FakeVersionedUser(id=1, token_version="current-version")

    result = await strategy.read_token(token, _FakeVersionedUserManager(user))

    assert result is None


async def test_read_token_claims_returns_claims_after_the_read_token_checks():
    strategy = FastDomainJWTStrategy(
        secret=TEST_SECRET,
        lifetime_seconds=1800,
        token_audience="mine-dashboard",
        algorithm="HS256",
    )
    user = _FakeVersionedUser(id=1, token_version="v1")
    token = await strategy.write_token(user)

    claims = await strategy.read_token_claims(token, _FakeVersionedUserManager(user))
    stale_claims = await strategy.read_token_claims(
        token, _FakeVersionedUserManager(_FakeVersionedUser(id=1, token_version="v2"))
    )

    assert claims is not None
    assert claims["sub"] == "1"
    assert isinstance(claims["iat"], int)
    assert stale_claims is None
    assert await strategy.read_token_claims(None, _FakeVersionedUserManager(user)) is None


NOW = datetime(2026, 10, 27, 12, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    ("iat_offset_seconds", "expected"),
    [
        pytest.param(0, True, id="issued-now"),
        pytest.param(-600, True, id="exactly-at-max-age"),
        pytest.param(-601, False, id="older-than-max-age"),
        pytest.param(TOKEN_IAT_FUTURE_LEEWAY_SECONDS, True, id="future-within-leeway"),
        pytest.param(TOKEN_IAT_FUTURE_LEEWAY_SECONDS + 1, False, id="future-beyond-leeway"),
    ],
)
def test_is_token_recently_issued_applies_max_age_and_future_leeway(
    iat_offset_seconds,
    expected,
):
    claims = {"iat": int(NOW.timestamp()) + iat_offset_seconds}

    assert is_token_recently_issued(claims, max_age_seconds=600, now=NOW) is expected


@pytest.mark.parametrize(
    "claims",
    [
        pytest.param({}, id="missing-iat"),
        pytest.param({"iat": None}, id="null-iat"),
        pytest.param({"iat": str(int(NOW.timestamp()))}, id="string-iat"),
        pytest.param({"iat": True}, id="boolean-iat"),
        pytest.param({"iat": float("nan")}, id="nan-iat"),
    ],
)
def test_is_token_recently_issued_rejects_missing_or_non_numeric_iat(claims):
    assert is_token_recently_issued(claims, max_age_seconds=600, now=NOW) is False
