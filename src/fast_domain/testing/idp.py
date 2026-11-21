"""Test double for an external OAuth IdP: ``mock_external_idp``.

Downstream applications use it to test the config hook wiring of
``config.ai.external_auth`` without network access. It generates RSA keys,
serves their JWKS to the shared JWKS cache
(``fast_domain.auth.jwks_cache``), and mints signed access tokens.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from functools import cache
from typing import Any
from uuid import uuid4

import httpx
import pytest

DEFAULT_IDP_ISSUER = "https://idp.example.test/"
DEFAULT_IDP_JWKS_URL = "https://idp.example.test/.well-known/jwks.json"
DEFAULT_IDP_AUDIENCE = "https://api.example.test/mcp"
DEFAULT_IDP_SUBJECT = "idp|operator"


def _generate_private_key() -> Any:
    from cryptography.hazmat.primitives.asymmetric import rsa

    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@cache
def _default_private_key() -> Any:
    # Key generation dominates the cost of the helper; one shared test key is
    # enough for the default signing key.
    return _generate_private_key()


@dataclass
class MockExternalIdp:
    """Handle returned by ``mock_external_idp``.

    ``jwks_payload`` and ``fetch_error`` are knobs for failure tests: when set,
    the next JWKS fetches return the payload or raise the error instead of the
    generated key set. ``fetched_urls`` records every JWKS fetch.
    """

    issuer: str
    jwks_url: str
    audience: str
    subject: str
    default_kid: str
    keys: dict[str, Any]
    fetched_urls: list[str] = field(default_factory=list)
    jwks_payload: Any = None
    fetch_error: Exception | None = None

    def jwks(self) -> dict[str, Any]:
        """The JWKS document of the generated keys."""
        import jwt

        keys = []
        for kid, private_key in self.keys.items():
            jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
            jwk.update({"kid": kid, "use": "sig", "alg": "RS256"})
            keys.append(jwk)
        return {"keys": keys}

    def add_key(self, kid: str | None = None) -> str:
        """Add a new signing key (key rotation) and return its ``kid``."""
        kid = kid or uuid4().hex
        self.keys[kid] = _generate_private_key()
        return kid

    def public_key_pem(self, kid: str | None = None) -> str:
        """PEM of a public key, for algorithm-confusion tests."""
        from cryptography.hazmat.primitives import serialization

        private_key = self.keys[kid or self.default_kid]
        return (
            private_key.public_key()
            .public_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            .decode("ascii")
        )

    def mint(
        self,
        *,
        headers: dict[str, Any] | None = None,
        algorithm: str = "RS256",
        key: Any = None,
        **claims: Any,
    ) -> str:
        """Sign an access token.

        Keyword arguments override the default claims (``iss``, ``aud``,
        ``sub``, ``iat``, ``exp``); a value of ``None`` removes the claim.
        ``headers`` overrides the JWS header (default ``{"kid": default_kid}``,
        ``None`` removes an entry). The signing key is the one named by the
        ``kid`` header unless ``key`` is given.
        """
        import jwt

        now = int(time.time())
        payload: dict[str, Any] = {
            "iss": self.issuer,
            "aud": self.audience,
            "sub": self.subject,
            "iat": now,
            "exp": now + 300,
        }
        payload.update(claims)
        payload = {name: value for name, value in payload.items() if value is not None}

        header: dict[str, Any] = {"kid": self.default_kid}
        header.update(headers or {})
        header = {name: value for name, value in header.items() if value is not None}

        if key is None:
            key = self.keys.get(header.get("kid"), self.keys[self.default_kid])
        return jwt.encode(payload, key, algorithm=algorithm, headers=header)


def mock_external_idp(
    monkeypatch: pytest.MonkeyPatch,
    *,
    issuer: str = DEFAULT_IDP_ISSUER,
    jwks_url: str = DEFAULT_IDP_JWKS_URL,
    audience: str = DEFAULT_IDP_AUDIENCE,
    subject: str = DEFAULT_IDP_SUBJECT,
) -> MockExternalIdp:
    """Mock an external IdP for ``config.ai.external_auth`` tests.

    Serves the IdP JWKS to the shared JWKS cache without network access and
    resets that cache for the test (the previous cache is restored afterwards).
    Use ``idp.issuer`` and ``idp.jwks_url`` in ``McpExternalAuthConfig``, set
    ``resource`` to ``idp.audience`` (or pass ``audience=`` your resource), and
    mint tokens with ``idp.mint(...)``.
    """
    from fast_domain.auth import jwks_cache

    kid = uuid4().hex
    idp = MockExternalIdp(
        issuer=issuer,
        jwks_url=jwks_url,
        audience=audience,
        subject=subject,
        default_kid=kid,
        keys={kid: _default_private_key()},
    )

    async def fetch_jwks(url: str) -> Any:
        idp.fetched_urls.append(url)
        if url != idp.jwks_url:
            raise httpx.ConnectError(f"No mock JWKS is served at {url}")
        if idp.fetch_error is not None:
            raise idp.fetch_error
        if idp.jwks_payload is not None:
            return idp.jwks_payload
        return idp.jwks()

    monkeypatch.setattr(jwks_cache, "fetch_jwks", fetch_jwks)
    monkeypatch.setattr(jwks_cache, "_cache", {})
    monkeypatch.setattr(jwks_cache, "_locks", {})
    return idp
