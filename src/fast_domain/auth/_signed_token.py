"""HMAC-signed claims shared by the CSRF token and the login-device token.

Internal to ``fast_domain.auth``. A signed token is ``<payload>.<signature>``.
The payload is the claims as compact JSON with sorted keys, the signature is
HMAC-SHA256 over the encoded payload text, and both parts are base64url text
without padding.

Each caller owns what differs between the two tokens: the signing key and
the claims with their checks. Each caller also splits its token string into
the two parts.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from collections.abc import Callable
from typing import Any


def urlsafe_encode(value: bytes) -> str:
    """Encode bytes as base64url text without padding."""
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def urlsafe_decode(value: str) -> bytes:
    """Decode base64url text; raise ``ValueError`` when it is malformed.

    The text is validated, not filtered: non-ASCII text, whitespace, and any
    other character that is not base64 make it malformed.
    """
    encoded = value.encode("ascii")
    padded = encoded + b"=" * (-len(encoded) % 4)
    return base64.b64decode(padded, altchars=b"-_", validate=True)


def _signature(key: bytes, encoded_payload: str) -> bytes:
    return hmac.new(key, encoded_payload.encode("ascii"), hashlib.sha256).digest()


def sign_claims(claims: dict[str, Any], key: bytes) -> str:
    """Return ``<payload>.<signature>`` for the claims."""
    encoded_payload = urlsafe_encode(
        json.dumps(claims, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    return f"{encoded_payload}.{urlsafe_encode(_signature(key, encoded_payload))}"


def verify_claims(
    encoded_payload: str,
    encoded_signature: str,
    signing_key: Callable[[], bytes],
) -> dict[str, Any] | None:
    """Return the claims of a correctly signed token, or ``None``.

    A malformed part, a wrong signature, and a payload that is not a JSON
    object all give ``None``. None of them raises.

    ``signing_key`` is called only after both parts have decoded, and an error
    it raises (no key material is configured) is not caught. The payload is
    parsed only after its signature has been verified.
    """
    try:
        payload = urlsafe_decode(encoded_payload)
        signature = urlsafe_decode(encoded_signature)
    except ValueError:
        # binascii.Error and UnicodeEncodeError are both ValueError.
        return None

    expected_signature = _signature(signing_key(), encoded_payload)
    if not hmac.compare_digest(signature, expected_signature):
        return None

    try:
        claims = json.loads(payload)
    except (ValueError, RecursionError):
        return None
    return claims if isinstance(claims, dict) else None
