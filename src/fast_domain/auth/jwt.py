"""JWT helpers for fast-domain authentication."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi_users import exceptions, models
from fastapi_users.authentication import JWTStrategy
from fastapi_users.manager import BaseUserManager
from jwt.algorithms import RSAAlgorithm

DEFAULT_TOKEN_AUDIENCE = ["fastapi-users:auth"]
ASYMMETRIC_JWT_ALGORITHMS = {"RS256", "RS384", "RS512"}

# Fields RFC 7517/7518 reserve for RSA *private* key material. A JWK built from
# a genuine public key never has these; their presence means the "public" key
# fed into public_key_to_jwk() was actually a private key.
PRIVATE_MATERIAL_FIELDS = {"d", "p", "q", "dp", "dq", "qi", "oth"}

# Clock-skew leeway when comparing a token's iat with the local clock.
TOKEN_IAT_FUTURE_LEEWAY_SECONDS = 60


def normalize_token_audience(audience: str | list[str] | tuple[str, ...]) -> list[str]:
    if isinstance(audience, str):
        return [audience]
    return list(audience)


def is_asymmetric_jwt_algorithm(algorithm: str) -> bool:
    return algorithm.upper() in ASYMMETRIC_JWT_ALGORITHMS


def _secret_value(value: Any) -> Any:
    if hasattr(value, "get_secret_value"):
        return value.get_secret_value()
    return value


def _utc_isoformat_from_epoch(epoch_seconds: int) -> str:
    return (
        datetime.fromtimestamp(epoch_seconds, timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def get_token_expiration_metadata(token: str, *, now: datetime | None = None) -> dict[str, Any]:
    """Return response expiration metadata derived from a JWT exp claim."""
    payload = jwt.decode(
        token,
        options={
            "verify_signature": False,
            "verify_exp": False,
            "verify_aud": False,
            "verify_iss": False,
        },
    )
    exp = payload.get("exp")
    if isinstance(exp, bool) or not isinstance(exp, int):
        raise ValueError("JWT access token must include a numeric exp claim")

    response_now = now or datetime.now(timezone.utc)
    return {
        "expires_in": max(0, exp - int(response_now.timestamp())),
        "expires_at": _utc_isoformat_from_epoch(exp),
    }


def build_token_expiration_metadata(
    exp_epoch: int,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Return response expiration metadata from a known JWT exp epoch."""
    response_now = now or datetime.now(timezone.utc)
    return {
        "expires_in": max(0, exp_epoch - int(response_now.timestamp())),
        "expires_at": _utc_isoformat_from_epoch(exp_epoch),
    }


def is_token_recently_issued(
    claims: dict[str, Any],
    *,
    max_age_seconds: int,
    now: datetime | None = None,
) -> bool:
    """Return True when ``claims`` carry a numeric ``iat`` no older than ``max_age_seconds``.

    A missing or non-numeric ``iat`` fails, and so does an ``iat`` more than
    ``TOKEN_IAT_FUTURE_LEEWAY_SECONDS`` ahead of the local clock.
    """
    iat = claims.get("iat")
    if isinstance(iat, bool) or not isinstance(iat, (int, float)):
        return False
    age = (now or datetime.now(timezone.utc)).timestamp() - iat
    return -TOKEN_IAT_FUTURE_LEEWAY_SECONDS <= age <= max_age_seconds


class FastDomainJWTStrategy(JWTStrategy):
    """JWT strategy with configurable client-verification claims."""

    def __init__(
        self,
        *,
        secret: str,
        lifetime_seconds: int | None,
        token_audience: str | list[str],
        algorithm: str,
        public_key: str | None = None,
        issuer: str | None = None,
        include_iat: bool = True,
        include_role: bool = False,
        key_id: str | None = None,
    ):
        token_audience_claim = (
            token_audience if isinstance(token_audience, str) else list(token_audience)
        )
        super().__init__(
            secret=secret,
            lifetime_seconds=lifetime_seconds,
            token_audience=normalize_token_audience(token_audience),
            algorithm=algorithm,
            public_key=public_key,
        )
        self.token_audience_claim = token_audience_claim
        self.issuer = issuer
        self.include_iat = include_iat
        self.include_role = include_role
        self.key_id = key_id

    def _build_token_payload(self, user: models.UP, now: datetime) -> tuple[dict[str, Any], int | None]:
        payload: dict[str, Any] = {
            "sub": str(user.id),
            "aud": self.token_audience_claim,
        }

        if self.issuer:
            payload["iss"] = self.issuer
        if self.include_iat:
            payload["iat"] = now
        exp_epoch = None
        if self.lifetime_seconds is not None:
            exp_at = now + timedelta(seconds=self.lifetime_seconds)
            exp_epoch = int(exp_at.timestamp())
            payload["exp"] = exp_at
        if self.include_role:
            role = getattr(user, "role", None)
            if role is not None:
                # Display hint only. Authorization must read the current DB role.
                payload["role"] = role

        token_version = getattr(user, "token_version", None)
        if token_version is not None:
            # Security check, not a display hint: read_token() rejects a token whose
            # token_version no longer matches the current row (see issue #387).
            payload["token_version"] = token_version

        return payload, exp_epoch

    async def write_token(self, user: models.UP) -> str:
        now = datetime.now(timezone.utc)
        payload, exp_epoch = self._build_token_payload(user, now)
        headers = {"kid": self.key_id} if self.key_id else None
        return jwt.encode(
            payload,
            _secret_value(self.encode_key),
            algorithm=self.algorithm,
            headers=headers,
        )

    async def write_token_with_metadata(self, user: models.UP) -> tuple[str, dict[str, Any]]:
        now = datetime.now(timezone.utc)
        payload, exp_epoch = self._build_token_payload(user, now)
        if exp_epoch is None:
            raise ValueError("JWT access token must include an exp claim")

        headers = {"kid": self.key_id} if self.key_id else None
        token = jwt.encode(
            payload,
            _secret_value(self.encode_key),
            algorithm=self.algorithm,
            headers=headers,
        )
        return token, build_token_expiration_metadata(exp_epoch, now=now)

    async def _read_verified_token(
        self,
        token: str | None,
        user_manager: BaseUserManager[models.UP, models.ID],
    ) -> tuple[models.UP, dict[str, Any]] | None:
        if token is None:
            return None

        try:
            data = jwt.decode(
                token,
                _secret_value(self.decode_key),
                algorithms=[self.algorithm],
                audience=self.token_audience,
                issuer=self.issuer,
            )
            user_id = data.get("sub")
            if user_id is None:
                return None
        except jwt.PyJWTError:
            return None

        try:
            parsed_id = user_manager.parse_id(user_id)
            user = await user_manager.get(parsed_id)
        except (exceptions.UserNotExists, exceptions.InvalidID):
            return None

        expected_token_version = getattr(user, "token_version", None)
        if expected_token_version is not None and data.get("token_version") != expected_token_version:
            # The row was deleted and its id reused (or the version was otherwise
            # invalidated) since this token was issued; fail closed.
            return None

        return user, data

    async def read_token(
        self,
        token: str | None,
        user_manager: BaseUserManager[models.UP, models.ID],
    ) -> models.UP | None:
        verified = await self._read_verified_token(token, user_manager)
        return None if verified is None else verified[0]

    async def read_token_claims(
        self,
        token: str | None,
        user_manager: BaseUserManager[models.UP, models.ID],
    ) -> dict[str, Any] | None:
        """Return the claims of ``token`` after the same checks as ``read_token``."""
        verified = await self._read_verified_token(token, user_manager)
        return None if verified is None else verified[1]


def public_key_to_jwk(
    public_key: str,
    *,
    algorithm: str,
    key_id: str | None,
) -> dict[str, Any]:
    rsa_algorithm = RSAAlgorithm(hashes.SHA256)
    prepared_public_key = rsa_algorithm.prepare_key(public_key)
    if isinstance(prepared_public_key, rsa.RSAPrivateKey):
        # RSAAlgorithm.prepare_key() tries load_pem_private_key() first, so a
        # private PEM pasted into the public_key field parses "successfully"
        # here. Fail closed instead of publishing it via JWKS (issue #381).
        raise ValueError(
            "public_key material is a private key, not a public key; check "
            "for a config.auth.private_key/public_key mix-up and rotate both "
            "keys if this was ever deployed"
        )
    jwk = json.loads(RSAAlgorithm.to_jwk(prepared_public_key))
    for leaked_field in PRIVATE_MATERIAL_FIELDS:
        jwk.pop(leaked_field, None)
    jwk["use"] = "sig"
    jwk["alg"] = algorithm
    if key_id:
        jwk["kid"] = key_id
    return jwk
