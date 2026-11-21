"""Unit tests for the shared JWKS cache used by Google and the MCP external IdP."""

import asyncio
import json
from types import SimpleNamespace

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from fast_domain.auth import jwks_cache
from fast_domain.auth.jwks_cache import (
    JWKS_REFRESH_COOLDOWN_SECONDS,
    JWKSKeyNotFoundError,
    JWKSUnavailableError,
    load_jwks_key,
    reset_jwks_cache,
)
from fast_domain.egress.config import EGRESS_PROFILE_AUTH

URL = "https://idp.example.test/jwks.json"


def _rsa_jwk(kid):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    jwk["kid"] = kid
    return jwk


RSA_JWK_A = _rsa_jwk("key-a")
RSA_JWK_B = _rsa_jwk("key-b")
EC_JWK = json.loads(
    jwt.algorithms.ECAlgorithm.to_jwk(
        ec.generate_private_key(ec.SECP256R1()).public_key()
    )
)
EC_JWK["kid"] = "key-ec"


@pytest.fixture(autouse=True)
def clean_cache():
    reset_jwks_cache()
    yield
    reset_jwks_cache()


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    # Replace the module's `time` reference, not time.monotonic itself: the
    # asyncio event loop reads the real clock.
    monkeypatch.setattr(
        jwks_cache, "time", SimpleNamespace(monotonic=lambda: now[0])
    )
    return now


def _fetcher(payload):
    calls = []

    async def fetch(url):
        calls.append(url)
        if isinstance(payload, Exception):
            raise payload
        return payload

    fetch.calls = calls
    return fetch


async def test_known_kid_is_served_from_the_cache():
    fetch = _fetcher({"keys": [RSA_JWK_A]})

    first = await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch)
    second = await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch)

    assert first is not None
    assert second is first
    assert fetch.calls == [URL]


async def test_cached_keys_are_refetched_after_the_ttl(clock):
    fetch = _fetcher({"keys": [RSA_JWK_A]})

    await load_jwks_key(URL, "key-a", ttl_seconds=100, fetch=fetch)
    clock[0] += 99
    await load_jwks_key(URL, "key-a", ttl_seconds=100, fetch=fetch)
    assert len(fetch.calls) == 1
    clock[0] += 1
    await load_jwks_key(URL, "key-a", ttl_seconds=100, fetch=fetch)

    assert len(fetch.calls) == 2


async def test_unknown_kid_refresh_is_limited_by_the_cooldown(clock):
    fetch = _fetcher({"keys": [RSA_JWK_A]})
    await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch)

    for _ in range(3):
        with pytest.raises(JWKSKeyNotFoundError):
            await load_jwks_key(URL, "nope", ttl_seconds=3600, fetch=fetch)
    assert len(fetch.calls) == 2

    clock[0] += JWKS_REFRESH_COOLDOWN_SECONDS
    with pytest.raises(JWKSKeyNotFoundError):
        await load_jwks_key(URL, "nope", ttl_seconds=3600, fetch=fetch)

    assert len(fetch.calls) == 3


async def test_cooldown_is_tracked_per_url(clock):
    fetch = _fetcher({"keys": [RSA_JWK_A]})
    other_url = "https://other.example.test/jwks.json"

    for url in (URL, other_url):
        await load_jwks_key(url, "key-a", ttl_seconds=3600, fetch=fetch)
        with pytest.raises(JWKSKeyNotFoundError):
            await load_jwks_key(url, "nope", ttl_seconds=3600, fetch=fetch)

    assert fetch.calls == [URL, URL, other_url, other_url]


async def test_new_key_appearing_after_refresh_is_returned():
    payload = {"keys": [RSA_JWK_A]}
    fetch = _fetcher(payload)
    await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch)

    payload["keys"] = [RSA_JWK_A, RSA_JWK_B]
    key = await load_jwks_key(URL, "key-b", ttl_seconds=3600, fetch=fetch)

    assert key is not None
    assert len(fetch.calls) == 2


async def test_only_rsa_keys_with_a_kid_are_kept():
    without_kid = {k: v for k, v in RSA_JWK_B.items() if k != "kid"}
    fetch = _fetcher({"keys": [RSA_JWK_A, EC_JWK, without_kid, "junk", 5, {}]})

    assert await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch)
    with pytest.raises(JWKSKeyNotFoundError):
        await load_jwks_key(URL, "key-ec", ttl_seconds=3600, fetch=fetch)


@pytest.mark.parametrize(
    "payload",
    [{}, {"keys": []}, {"keys": "x"}, "invalid", [], None, {"keys": [EC_JWK]}],
)
async def test_unusable_key_set_is_unavailable(payload):
    with pytest.raises(JWKSUnavailableError):
        await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=_fetcher(payload))


@pytest.mark.parametrize(
    "error", [httpx.ConnectError("down"), httpx.ReadTimeout("slow"), ValueError("json")]
)
async def test_fetch_failure_is_unavailable(error):
    with pytest.raises(JWKSUnavailableError):
        await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=_fetcher(error))


async def test_concurrent_lookups_share_one_fetch():
    calls = []

    async def fetch(url):
        calls.append(url)
        await asyncio.sleep(0)
        return {"keys": [RSA_JWK_A]}

    await asyncio.gather(
        *[load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch) for _ in range(10)]
    )

    assert calls == [URL]


async def test_default_fetcher_is_looked_up_at_call_time(monkeypatch):
    calls = []

    async def replacement(url):
        calls.append(url)
        return {"keys": [RSA_JWK_A]}

    monkeypatch.setattr(jwks_cache, "fetch_jwks", replacement)

    assert await load_jwks_key(URL, "key-a", ttl_seconds=3600)
    assert calls == [URL]


async def test_fetch_uses_the_auth_egress_profile_without_redirects(monkeypatch):
    seen = {}

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, **kwargs):
            seen["get"] = (url, kwargs)
            return httpx.Response(
                200, json={"keys": []}, request=httpx.Request("GET", url)
            )

    def build_client(**kwargs):
        seen["build"] = kwargs
        return FakeClient()

    monkeypatch.setattr(jwks_cache, "build_routed_async_httpx_client", build_client)

    assert await jwks_cache.fetch_jwks(URL) == {"keys": []}
    assert seen["build"] == {"profile": EGRESS_PROFILE_AUTH, "timeout": 10.0}
    assert seen["get"] == (URL, {"timeout": 10.0})
