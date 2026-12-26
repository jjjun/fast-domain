"""Unit tests for the signed-claims codec behind the CSRF and login-device tokens.

The two validators are covered with tokens issued before the codec was shared
in ``test_auth_token_vectors.py``. This module covers the codec itself.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import random
from types import SimpleNamespace

import pytest

from fast_domain.auth._signed_token import (
    sign_claims,
    urlsafe_decode,
    urlsafe_encode,
    verify_claims,
)

KEY = b"signed-token-test-key"
CLAIMS = {"b": 1, "a": "x", "c": ["\u00e9", None, True]}
# Built with the helpers csrf.py and rate_limit.py each had at commit aaaa2e66.
SIGNED = (
    "eyJhIjoieCIsImIiOjEsImMiOlsiXHUwMGU5IixudWxsLHRydWVdfQ"
    ".qAlWMuyqU3oZo-kRdZx33icYwEP_8QsrIr_yQYUAXBY"
)
PAYLOAD, SIGNATURE = SIGNED.split(".")


def _key() -> bytes:
    return KEY


def _never_called() -> bytes:
    raise AssertionError("the signing key must not be derived for this token")


def _signed(payload: bytes, key: bytes = KEY) -> tuple[str, str]:
    encoded_payload = base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")
    signature = hmac.new(key, encoded_payload.encode("ascii"), hashlib.sha256).digest()
    return (
        encoded_payload,
        base64.urlsafe_b64encode(signature).rstrip(b"=").decode("ascii"),
    )


@pytest.mark.parametrize("size", range(0, 40))
def test_urlsafe_text_round_trips_without_padding(size):
    value = bytes(range(200, 200 + size))

    encoded = urlsafe_encode(value)

    assert "=" not in encoded
    assert encoded == base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")
    assert urlsafe_decode(encoded) == value


def test_urlsafe_encode_uses_the_url_safe_alphabet():
    assert urlsafe_encode(b"\xfb\xff\xbf") == "-_-_"
    assert urlsafe_decode("-_-_") == b"\xfb\xff\xbf"


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("YW!Jj", id="bang"),
        pytest.param("YW Jj", id="space"),
        pytest.param(" YWJj", id="leading-space"),
        pytest.param("YWJj ", id="trailing-space"),
        pytest.param("YWJj\n", id="trailing-newline"),
        pytest.param("YWJj\r\n", id="trailing-crlf"),
        pytest.param("YW\tJj", id="tab"),
        pytest.param("YWJj\x00", id="nul"),
        pytest.param("YW.Jj", id="dot"),
        pytest.param("YW%4Ajj", id="percent-escape"),
        pytest.param("YWJj==", id="padding-on-complete-text"),
        pytest.param("YQ===", id="excess-padding"),
        pytest.param("YQ==YQ==", id="data-after-padding"),
        pytest.param("=YWJj", id="leading-padding"),
        pytest.param("Y=WJj", id="padding-inside"),
        pytest.param("Y", id="impossible-length"),
        pytest.param("\u00e9", id="non-ascii"),
        pytest.param("YWJj\u00e9", id="non-ascii-suffix"),
        pytest.param("\uff39\uff37\uff2a\uff4a", id="fullwidth"),
        pytest.param("YWJj\ud800", id="lone-surrogate"),
    ],
)
def test_urlsafe_decode_rejects_malformed_text(text):
    # base64.urlsafe_b64decode would skip most of these characters.
    with pytest.raises(ValueError):
        urlsafe_decode(text)


def test_sign_claims_writes_compact_sorted_json_and_an_hmac_sha256_signature():
    token = sign_claims(CLAIMS, KEY)

    assert token == SIGNED
    payload, signature = token.split(".")
    assert (
        urlsafe_decode(payload) == b'{"a":"x","b":1,"c":["\\u00e9",null,true]}'
    )
    assert (
        urlsafe_decode(signature)
        == hmac.new(KEY, payload.encode("ascii"), hashlib.sha256).digest()
    )


def test_verify_claims_returns_the_claims_of_a_signed_token():
    assert verify_claims(PAYLOAD, SIGNATURE, _key) == CLAIMS
    assert verify_claims(*sign_claims({}, KEY).split("."), _key) == {}


@pytest.mark.parametrize(
    ("payload", "signature"),
    [
        pytest.param(PAYLOAD, SIGNATURE[:-1], id="truncated-signature"),
        pytest.param(PAYLOAD, "", id="empty-signature"),
        pytest.param(PAYLOAD, "A" + SIGNATURE[1:], id="altered-signature"),
        pytest.param(PAYLOAD, SIGNATURE + SIGNATURE, id="doubled-signature"),
        pytest.param(PAYLOAD[:-1], SIGNATURE, id="truncated-payload"),
        pytest.param("", SIGNATURE, id="empty-payload"),
        pytest.param("e30", SIGNATURE, id="another-payload"),
        pytest.param(SIGNATURE, PAYLOAD, id="swapped-parts"),
    ],
)
def test_verify_claims_rejects_a_wrong_signature(payload, signature):
    assert verify_claims(payload, signature, _key) is None


def test_verify_claims_rejects_a_token_signed_with_another_key():
    assert verify_claims(PAYLOAD, SIGNATURE, lambda: b"another-key") is None


@pytest.mark.parametrize(
    ("payload", "signature"),
    [
        pytest.param(PAYLOAD[:5] + "!" + PAYLOAD[5:], SIGNATURE, id="bang-in-payload"),
        pytest.param(PAYLOAD + "\n", SIGNATURE, id="newline-after-payload"),
        pytest.param(PAYLOAD + "\u00e9", SIGNATURE, id="non-ascii-in-payload"),
        pytest.param(PAYLOAD + ".x", SIGNATURE, id="dot-in-payload"),
        pytest.param(
            PAYLOAD, SIGNATURE[:5] + "!!" + SIGNATURE[5:], id="bangs-in-signature"
        ),
        pytest.param(
            PAYLOAD, SIGNATURE[:5] + "   " + SIGNATURE[5:], id="spaces-in-signature"
        ),
        pytest.param(PAYLOAD, SIGNATURE + "\n\n", id="newlines-after-signature"),
        pytest.param(PAYLOAD, SIGNATURE + "==", id="excess-padding"),
        pytest.param(PAYLOAD, SIGNATURE + "=garbage", id="data-after-padding"),
        pytest.param(PAYLOAD, SIGNATURE + "\u00e9", id="non-ascii-in-signature"),
        pytest.param(PAYLOAD, SIGNATURE + ".x", id="dot-in-signature"),
    ],
)
def test_verify_claims_rejects_malformed_parts_before_deriving_the_key(
    payload, signature
):
    # A lenient decoder skips the extra characters of the signature rows and
    # would accept them as another spelling of the valid signature.
    assert verify_claims(payload, signature, _never_called) is None


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param(b"", id="empty"),
        pytest.param(b"not json", id="not-json"),
        pytest.param(b"\xff\xfe\xfd", id="invalid-utf8"),
        pytest.param(b"[]", id="array"),
        pytest.param(b'"text"', id="string"),
        pytest.param(b"1", id="number"),
        pytest.param(b"null", id="null"),
        pytest.param(b"[" * 100_000, id="deeply-nested"),
        pytest.param(b'{"n":' + b"9" * 5_000 + b"}", id="oversized-integer"),
    ],
)
def test_verify_claims_rejects_a_signed_payload_that_is_not_a_json_object(payload):
    assert verify_claims(*_signed(payload), _key) is None


def test_verify_claims_does_not_parse_an_unsigned_payload(monkeypatch):
    from fast_domain.auth import _signed_token

    def fail(_payload):
        raise AssertionError("the payload must not be parsed before its signature")

    # Replace the module's reference only, not json.loads for the whole process.
    monkeypatch.setattr(_signed_token, "json", SimpleNamespace(loads=fail))
    encoded_payload, _signature = _signed(b"[" * 100_000)

    assert verify_claims(encoded_payload, SIGNATURE, _key) is None


@pytest.mark.parametrize("size", [0, 1, 31, 32, 33, 64])
def test_verify_claims_compares_a_signature_of_any_length_in_one_call(
    monkeypatch, size
):
    """No check of the length comes before the constant-time comparison."""
    from fast_domain.auth import _signed_token

    calls = []

    def compare_digest(left, right):
        calls.append((left, right))
        return hmac.compare_digest(left, right)

    # Replace the module's reference only, not hmac for the whole process.
    monkeypatch.setattr(
        _signed_token,
        "hmac",
        SimpleNamespace(new=hmac.new, compare_digest=compare_digest),
    )
    signature = b"\x00" * size
    expected = hmac.new(KEY, PAYLOAD.encode("ascii"), hashlib.sha256).digest()

    assert verify_claims(PAYLOAD, urlsafe_encode(signature), _key) is None
    assert calls == [(signature, expected)]


def test_verify_claims_does_not_hide_a_signing_key_error():
    def missing_key() -> bytes:
        raise RuntimeError("no key material")

    with pytest.raises(RuntimeError, match="no key material"):
        verify_claims(PAYLOAD, SIGNATURE, missing_key)


def test_verify_claims_never_raises_on_arbitrary_text():
    rng = random.Random(20261227)
    pool = (
        "ABCXYZabcxyz0189-_"
        "+/=. !\n\r\t\x00%"
        "\u00e9\u5024\uff21\ud800"
    )
    parts = ["", PAYLOAD, SIGNATURE]
    for _ in range(300):
        parts.append("".join(rng.choices(pool, k=rng.randrange(0, 60))))
    for _ in range(600):
        base = rng.choice([PAYLOAD, SIGNATURE])
        position = rng.randrange(0, len(base) + 1)
        parts.append(base[:position] + rng.choice(pool) + base[position:])

    pairs = [(rng.choice(parts), rng.choice(parts)) for _ in range(2_000)]
    for part in parts:
        pairs += [(PAYLOAD, part), (part, SIGNATURE), (part, part)]

    accepted = 0
    for payload, signature in pairs:
        claims = verify_claims(payload, signature, _key)
        if claims is not None:
            accepted += 1
            # Nothing but the signed payload with its own signature bytes.
            assert payload == PAYLOAD
            assert claims == CLAIMS
            assert urlsafe_decode(signature) == urlsafe_decode(SIGNATURE)

    assert accepted > 0
