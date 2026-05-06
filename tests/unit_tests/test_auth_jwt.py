from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
import pytest

from fast_domain.auth.jwt import (
    FastDomainJWTStrategy,
    build_token_expiration_metadata,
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


@pytest.mark.asyncio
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


@pytest.mark.asyncio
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


@pytest.mark.asyncio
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


@pytest.mark.asyncio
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
