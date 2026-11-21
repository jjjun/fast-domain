"""Unit tests for the shared JWKS cache used by Google and the MCP external IdP."""

import asyncio
import json
import logging
from types import SimpleNamespace

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa

from fast_domain.auth import jwks_cache
from fast_domain.auth.config import AuthConfig
from fast_domain.auth.google import (
    GOOGLE_JWKS_UNAVAILABLE,
    GoogleIdentityError,
    verify_google_id_token,
)
from fast_domain.auth.jwks_cache import (
    JWKS_FETCH_FAILURE_COOLDOWN_SECONDS,
    JWKS_REFRESH_COOLDOWN_SECONDS,
    JWKS_STALE_GRACE_SECONDS,
    JWKSKeyNotFoundError,
    JWKSUnavailableError,
    load_jwks_key,
    reset_jwks_cache,
)
from fast_domain.egress.config import EGRESS_PROFILE_AUTH

URL = "https://idp.example.test/jwks.json"
OTHER_URL = "https://other.example.test/jwks.json"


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


def _switchable_fetcher(outcome):
    """Like ``_fetcher``, but ``fetch.outcome`` can be replaced between calls."""
    calls = []

    async def fetch(url):
        calls.append(url)
        if isinstance(fetch.outcome, Exception):
            raise fetch.outcome
        return fetch.outcome

    fetch.calls = calls
    fetch.outcome = outcome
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


# --- failure cooldown ---------------------------------------------------------


@pytest.mark.parametrize("failure", [httpx.ConnectError("down"), {"keys": "x"}])
async def test_failed_fetch_is_not_retried_during_the_cooldown(clock, failure):
    fetch = _fetcher(failure)

    for _ in range(5):
        with pytest.raises(JWKSUnavailableError):
            await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch)
        clock[0] += 1

    assert fetch.calls == [URL]


async def test_concurrent_calls_during_an_outage_share_one_failed_fetch(clock):
    calls = []

    async def fetch(url):
        calls.append(url)
        await asyncio.sleep(0)
        raise httpx.ConnectError("down")

    results = await asyncio.gather(
        *[load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch) for _ in range(10)],
        return_exceptions=True,
    )

    assert calls == [URL]
    assert all(isinstance(result, JWKSUnavailableError) for result in results)


async def test_fetch_resumes_exactly_when_the_cooldown_ends(clock):
    fetch = _fetcher(httpx.ConnectError("down"))

    with pytest.raises(JWKSUnavailableError):
        await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch)
    clock[0] += JWKS_FETCH_FAILURE_COOLDOWN_SECONDS - 1
    with pytest.raises(JWKSUnavailableError):
        await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch)
    assert len(fetch.calls) == 1

    clock[0] += 1
    with pytest.raises(JWKSUnavailableError):
        await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch)

    assert len(fetch.calls) == 2


async def test_cooldown_starts_when_the_failure_is_observed(clock):
    calls = []

    async def fetch(url):
        calls.append(url)
        clock[0] += 10
        raise httpx.ReadTimeout("slow")

    with pytest.raises(JWKSUnavailableError):
        await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch)
    # The attempt began 10 s before the failure; the cooldown counts from the end.
    clock[0] += JWKS_FETCH_FAILURE_COOLDOWN_SECONDS - 1
    with pytest.raises(JWKSUnavailableError):
        await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch)
    assert len(calls) == 1

    clock[0] += 1
    with pytest.raises(JWKSUnavailableError):
        await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch)

    assert len(calls) == 2


async def test_fetch_recovers_after_the_cooldown_and_a_later_failure_restarts_it(
    clock,
):
    fetch = _switchable_fetcher(httpx.ConnectError("down"))
    with pytest.raises(JWKSUnavailableError):
        await load_jwks_key(URL, "key-a", ttl_seconds=100, fetch=fetch)

    clock[0] += JWKS_FETCH_FAILURE_COOLDOWN_SECONDS
    fetch.outcome = {"keys": [RSA_JWK_A]}
    key = await load_jwks_key(URL, "key-a", ttl_seconds=100, fetch=fetch)
    assert key is not None
    assert await load_jwks_key(URL, "key-a", ttl_seconds=100, fetch=fetch) is key
    assert len(fetch.calls) == 2

    # Expire the key set and fail again: the stale key is served, and the new
    # failure starts its own cooldown.
    clock[0] += 100
    fetch.outcome = httpx.ConnectError("down")
    assert await load_jwks_key(URL, "key-a", ttl_seconds=100, fetch=fetch) is key
    assert len(fetch.calls) == 3
    clock[0] += JWKS_FETCH_FAILURE_COOLDOWN_SECONDS - 1
    assert await load_jwks_key(URL, "key-a", ttl_seconds=100, fetch=fetch) is key
    assert len(fetch.calls) == 3
    clock[0] += 1
    assert await load_jwks_key(URL, "key-a", ttl_seconds=100, fetch=fetch) is key

    assert len(fetch.calls) == 4


async def test_failing_url_does_not_suppress_other_urls(clock):
    calls = []

    async def fetch(url):
        calls.append(url)
        if url == URL:
            raise httpx.ConnectError("down")
        return {"keys": [RSA_JWK_A]}

    with pytest.raises(JWKSUnavailableError):
        await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch)
    assert await load_jwks_key(OTHER_URL, "key-a", ttl_seconds=3600, fetch=fetch)
    with pytest.raises(JWKSUnavailableError):
        await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch)

    assert calls == [URL, OTHER_URL]


async def test_forced_refresh_is_suppressed_by_an_active_cooldown(clock):
    start = clock[0]
    calls = []

    async def fetch(url):
        calls.append(url)
        if len(calls) == 1:
            return {"keys": [RSA_JWK_A]}
        clock[0] += 35
        raise httpx.ReadTimeout("slow")

    await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch)
    with pytest.raises(JWKSUnavailableError):
        await load_jwks_key(URL, "nope", ttl_seconds=3600, fetch=fetch)
    assert len(calls) == 2

    # The forced-refresh limit is over, but the failure at start + 35 is not.
    clock[0] = start + JWKS_REFRESH_COOLDOWN_SECONDS
    with pytest.raises(JWKSUnavailableError):
        await load_jwks_key(URL, "nope", ttl_seconds=3600, fetch=fetch)

    assert len(calls) == 2


async def test_reset_clears_the_failure_cooldown(clock):
    fetch = _fetcher(httpx.ConnectError("down"))
    with pytest.raises(JWKSUnavailableError):
        await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch)

    reset_jwks_cache()
    with pytest.raises(JWKSUnavailableError):
        await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch)

    assert len(fetch.calls) == 2


async def test_fresh_key_set_is_unaffected_by_an_active_cooldown(clock):
    fetch = _switchable_fetcher({"keys": [RSA_JWK_A]})
    first = await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch)

    fetch.outcome = httpx.ConnectError("down")
    with pytest.raises(JWKSUnavailableError):
        await load_jwks_key(URL, "nope", ttl_seconds=3600, fetch=fetch)
    assert len(fetch.calls) == 2

    assert await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch) is first
    with pytest.raises(JWKSKeyNotFoundError):
        await load_jwks_key(URL, "nope-2", ttl_seconds=3600, fetch=fetch)

    assert len(fetch.calls) == 2


# --- stale on error -----------------------------------------------------------


async def test_expired_key_is_served_while_the_refresh_fails(clock):
    fetch = _switchable_fetcher({"keys": [RSA_JWK_A]})
    key = await load_jwks_key(URL, "key-a", ttl_seconds=100, fetch=fetch)

    clock[0] += 100
    fetch.outcome = httpx.ConnectError("down")
    assert await load_jwks_key(URL, "key-a", ttl_seconds=100, fetch=fetch) is key
    assert len(fetch.calls) == 2

    clock[0] += 5
    assert await load_jwks_key(URL, "key-a", ttl_seconds=100, fetch=fetch) is key
    with pytest.raises(JWKSUnavailableError):
        await load_jwks_key(URL, "nope", ttl_seconds=100, fetch=fetch)

    assert len(fetch.calls) == 2


async def test_unknown_kid_is_unavailable_when_the_first_refresh_fails(clock):
    fetch = _switchable_fetcher({"keys": [RSA_JWK_A]})
    await load_jwks_key(URL, "key-a", ttl_seconds=100, fetch=fetch)

    clock[0] += 100
    fetch.outcome = httpx.ConnectError("down")
    with pytest.raises(JWKSUnavailableError):
        await load_jwks_key(URL, "nope", ttl_seconds=100, fetch=fetch)

    # No forced refresh follows the failed refresh in the same call.
    assert len(fetch.calls) == 2


@pytest.mark.parametrize(
    ("ttl", "limit"),
    [(1000, 1000 + JWKS_STALE_GRACE_SECONDS), (100, 200)],
    ids=["ttl-above-grace", "ttl-below-grace"],
)
async def test_stale_key_is_bounded_by_ttl_plus_grace(clock, ttl, limit):
    start = clock[0]
    fetch = _switchable_fetcher({"keys": [RSA_JWK_A]})
    key = await load_jwks_key(URL, "key-a", ttl_seconds=ttl, fetch=fetch)
    fetch.outcome = httpx.ConnectError("down")

    clock[0] = start + limit - 1
    assert await load_jwks_key(URL, "key-a", ttl_seconds=ttl, fetch=fetch) is key

    clock[0] = start + limit
    with pytest.raises(JWKSUnavailableError):
        await load_jwks_key(URL, "key-a", ttl_seconds=ttl, fetch=fetch)


async def test_stale_key_is_bounded_when_the_fetch_is_suppressed(clock):
    start = clock[0]
    fetch = _switchable_fetcher({"keys": [RSA_JWK_A]})
    key = await load_jwks_key(URL, "key-a", ttl_seconds=100, fetch=fetch)
    fetch.outcome = httpx.ConnectError("down")

    clock[0] = start + 199
    assert await load_jwks_key(URL, "key-a", ttl_seconds=100, fetch=fetch) is key
    assert len(fetch.calls) == 2

    # The cooldown suppresses the fetch; the age alone decides.
    clock[0] = start + 200
    with pytest.raises(JWKSUnavailableError):
        await load_jwks_key(URL, "key-a", ttl_seconds=100, fetch=fetch)

    assert len(fetch.calls) == 2


async def test_nothing_is_served_stale_without_a_ttl(clock):
    fetch = _switchable_fetcher({"keys": [RSA_JWK_A]})
    await load_jwks_key(URL, "key-a", ttl_seconds=0, fetch=fetch)

    fetch.outcome = httpx.ConnectError("down")
    with pytest.raises(JWKSUnavailableError):
        await load_jwks_key(URL, "key-a", ttl_seconds=0, fetch=fetch)


async def test_recovery_replaces_the_stale_key_set(clock):
    fetch = _switchable_fetcher({"keys": [RSA_JWK_A, RSA_JWK_B]})
    await load_jwks_key(URL, "key-b", ttl_seconds=100, fetch=fetch)

    clock[0] += 100
    fetch.outcome = httpx.ConnectError("down")
    assert await load_jwks_key(URL, "key-b", ttl_seconds=100, fetch=fetch)

    clock[0] += JWKS_FETCH_FAILURE_COOLDOWN_SECONDS
    fetch.outcome = {"keys": [RSA_JWK_A]}
    assert await load_jwks_key(URL, "key-a", ttl_seconds=100, fetch=fetch)
    with pytest.raises(JWKSKeyNotFoundError):
        await load_jwks_key(URL, "key-b", ttl_seconds=100, fetch=fetch)


# --- logging ------------------------------------------------------------------


async def test_each_failed_fetch_logs_one_warning_and_suppressed_calls_none(
    clock, caplog
):
    fetch = _switchable_fetcher({"keys": [RSA_JWK_A]})
    await load_jwks_key(URL, "key-a", ttl_seconds=100, fetch=fetch)
    clock[0] += 100
    fetch.outcome = httpx.ConnectError("down")

    with caplog.at_level(logging.WARNING, logger="fast_domain.auth.jwks_cache"):
        for _ in range(3):
            await load_jwks_key(URL, "key-a", ttl_seconds=100, fetch=fetch)
        records = list(caplog.records)
        assert len(records) == 1

        clock[0] += JWKS_FETCH_FAILURE_COOLDOWN_SECONDS
        with pytest.raises(JWKSUnavailableError):
            await load_jwks_key(URL, "secret-kid-123", ttl_seconds=100, fetch=fetch)
        records = list(caplog.records)

    assert len(records) == 2
    assert all(record.levelno == logging.WARNING for record in records)
    text = records[0].getMessage()
    assert URL in text
    assert "JWKS fetch failed" in text
    assert "ConnectError" in text
    assert "cached_key_set_usable=True" in text
    assert "secret-kid-123" not in records[1].getMessage()


async def test_successful_fetches_and_cached_lookups_do_not_log(clock, caplog):
    fetch = _fetcher({"keys": [RSA_JWK_A]})

    with caplog.at_level(logging.DEBUG, logger="fast_domain.auth.jwks_cache"):
        await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch)
        await load_jwks_key(URL, "key-a", ttl_seconds=3600, fetch=fetch)

    assert caplog.records == []


# --- callers during the cooldown ------------------------------------------------

_GOOGLE_PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


async def test_google_sign_in_fails_fast_during_the_cooldown(clock, monkeypatch):
    calls = []

    async def fetch(url):
        calls.append(url)
        raise httpx.ConnectError("Google JWKS unavailable")

    monkeypatch.setattr("fast_domain.auth.google._fetch_google_jwks", fetch)
    auth_config = AuthConfig(
        google_client_id="google-client-id",
        google_jwks_url="https://example.test/google-jwks",
    )
    token = jwt.encode(
        {"sub": "google-subject"},
        _GOOGLE_PRIVATE_KEY,
        algorithm="RS256",
        headers={"kid": "google-key-1"},
    )

    for _ in range(2):
        with pytest.raises(GoogleIdentityError, match=GOOGLE_JWKS_UNAVAILABLE):
            await verify_google_id_token(token, auth_config=auth_config)

    assert len(calls) == 1


async def test_mcp_verifier_fails_fast_during_the_cooldown(clock, monkeypatch):
    pytest.importorskip("mcp")
    from fast_domain.ai.api.external_auth import (
        VerificationUnavailableError,
        verify_external_token,
    )
    from fast_domain.ai.config import McpExternalAuthConfig
    from fast_domain.testing import mock_external_idp

    idp = mock_external_idp(monkeypatch, audience="https://api.example.test/mcp")
    idp.fetch_error = httpx.ConnectError("idp down")
    external_auth = McpExternalAuthConfig(
        issuer=idp.issuer,
        jwks_url=idp.jwks_url,
        resource=idp.audience,
        allowed_subjects=[idp.subject],
    )

    for _ in range(2):
        with pytest.raises(VerificationUnavailableError):
            await verify_external_token(idp.mint(), external_auth)

    assert len(idp.fetched_urls) == 1
