"""Verification of access tokens issued by an external IdP for the MCP mount.

The verified principal is not mapped to a fast-domain user: no ``auth_users``
row is read or written. Only the subject allowlist and the required scopes
decide. The guard hands the verified issuer and subject to the mounted app as an
``McpPrincipal`` (``fast_domain.ai.principal``); registry tool handlers receive
no caller information. The signing key comes from the shared JWKS cache
(``fast_domain.auth.jwks_cache``).

PyJWT is imported here, so ``fast_domain.ai.api.auth_guard`` imports this module
lazily on the HTTP path only.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import jwt

from fast_domain.ai.config import McpExternalAuthConfig
from fast_domain.auth.jwks_cache import (
    JWKSKeyNotFoundError,
    JWKSUnavailableError,
    load_jwks_key,
)

EXTERNAL_TOKEN_LEEWAY_SECONDS = 60
REQUIRED_CLAIMS = ["exp", "iss", "aud", "sub"]

# Fixed, log-safe categories of ``InvalidExternalTokenError.detail``.
INVALID_TOKEN_DETAILS = (
    "malformed",
    "algorithm",
    "kid",
    "unknown_kid",
    "signature",
    "expired",
    "not_yet_valid",
    "audience",
    "missing_claim",
    "subject",
    "other",
)


@dataclass(frozen=True)
class ExternalPrincipal:
    """Subject and granted scopes of a verified external access token."""

    subject: str
    scopes: frozenset[str]


class ExternalAuthError(Exception):
    """Base class for verification failures; ``reason`` is a log-safe category."""

    reason = "unknown"


class InvalidExternalTokenError(ExternalAuthError):
    """Malformed, wrongly signed, expired, or issued for another party.

    ``detail`` is one of ``INVALID_TOKEN_DETAILS`` and only goes to the server
    log. ``token_audience`` is set for ``audience`` only, and only from a token
    whose signature was verified.
    """

    reason = "invalid_token"

    def __init__(self, detail: str = "other", *, token_audience: Any = None):
        super().__init__(detail)
        self.detail = detail
        self.token_audience = token_audience


class SubjectNotAllowedError(ExternalAuthError):
    """A valid token whose subject is not in ``allowed_subjects``.

    ``subject`` is the ``sub`` of the fully verified token.
    """

    reason = "subject_not_allowed"

    def __init__(self, subject: str | None = None):
        super().__init__()
        self.subject = subject


class InsufficientScopeError(ExternalAuthError):
    """A valid, allowed token that lacks a required scope."""

    reason = "insufficient_scope"


class VerificationUnavailableError(ExternalAuthError):
    """The IdP key set could not be fetched or parsed."""

    reason = "jwks_unavailable"


def peek_issuer(token: str) -> str | None:
    """Return the unverified ``iss`` claim of ``token`` or ``None``.

    The result only selects the verification path. Nothing derived from it is
    trusted: an external token is verified in full by ``verify_external_token``.
    """
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
    except (jwt.PyJWTError, TypeError, ValueError):
        return None
    issuer = claims.get("iss")
    return issuer if isinstance(issuer, str) else None


def unrouted_bearer_kind(token: str) -> str | None:
    """Classify a bearer value that did not take the external path.

    Returns ``"not_jwt"`` for a value that is not a parseable JWT (an opaque or
    encrypted access token), ``"other_issuer"`` for a JWT whose unverified
    ``iss`` is a string, and ``None`` otherwise. Only the category is returned:
    no claim of the unverified token leaves this function.
    """
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
    except (jwt.PyJWTError, TypeError, ValueError):
        return "not_jwt"
    if isinstance(claims.get("iss"), str):
        return "other_issuer"
    return None


def _claim_failure_detail(exc: Exception) -> str:
    """Map a PyJWT claim or signature failure to an ``INVALID_TOKEN_DETAILS`` entry."""
    if isinstance(exc, jwt.InvalidSignatureError):
        return "signature"
    if isinstance(exc, jwt.ExpiredSignatureError):
        return "expired"
    if isinstance(exc, jwt.ImmatureSignatureError):
        return "not_yet_valid"
    if isinstance(exc, jwt.InvalidAudienceError):
        return "audience"
    if isinstance(exc, jwt.MissingRequiredClaimError):
        return "missing_claim"
    if isinstance(exc, jwt.exceptions.InvalidSubjectError):
        return "subject"
    if isinstance(exc, jwt.InvalidAlgorithmError):
        return "algorithm"
    if isinstance(exc, jwt.DecodeError):
        return "malformed"
    return "other"


def _verified_audience(
    token: str, key: Any, external_auth: McpExternalAuthConfig
) -> Any:
    """Return ``aud`` of a token whose signature is verified, else ``None``.

    The same checks run again with only the audience check off, so the value
    never comes from a token whose signature check failed.
    """
    try:
        claims = jwt.decode(
            token,
            key,
            algorithms=list(external_auth.algorithms),
            issuer=external_auth.issuer,
            leeway=EXTERNAL_TOKEN_LEEWAY_SECONDS,
            options={"require": REQUIRED_CLAIMS, "verify_aud": False},
        )
    except (jwt.PyJWTError, KeyError, TypeError, ValueError):
        return None
    return claims.get("aud")


def _granted_scopes(claims: dict) -> frozenset[str]:
    """Union of the space-separated ``scope`` claim and the ``scp`` claim."""
    scopes: set[str] = set()
    scope = claims.get("scope")
    if isinstance(scope, str):
        scopes.update(scope.split())
    scp = claims.get("scp")
    if isinstance(scp, str):
        scopes.update(scp.split())
    elif isinstance(scp, list):
        scopes.update(item for item in scp if isinstance(item, str))
    return frozenset(scopes)


async def verify_external_token(
    token: str, external_auth: McpExternalAuthConfig
) -> ExternalPrincipal:
    """Verify ``token`` against ``external_auth`` and return its principal.

    Raises:
        InvalidExternalTokenError: the token cannot be accepted.
        SubjectNotAllowedError: the token is valid but its subject is not allowed.
        InsufficientScopeError: a required scope is missing.
        VerificationUnavailableError: the IdP key set is unavailable.
    """
    try:
        header = jwt.get_unverified_header(token)
    except (jwt.PyJWTError, TypeError, ValueError) as exc:
        raise InvalidExternalTokenError("malformed") from exc

    # Reject before any key lookup so a disallowed algorithm never triggers a
    # JWKS fetch.
    algorithm = header.get("alg")
    if not isinstance(algorithm, str) or algorithm not in external_auth.algorithms:
        raise InvalidExternalTokenError("algorithm")
    kid = header.get("kid")
    if not isinstance(kid, str) or not kid:
        raise InvalidExternalTokenError("kid")

    try:
        key = await load_jwks_key(
            external_auth.jwks_url,
            kid,
            ttl_seconds=external_auth.jwks_cache_seconds,
        )
    except JWKSKeyNotFoundError as exc:
        raise InvalidExternalTokenError("unknown_kid") from exc
    except JWKSUnavailableError as exc:
        raise VerificationUnavailableError() from exc

    try:
        claims = jwt.decode(
            token,
            key,
            algorithms=list(external_auth.algorithms),
            audience=external_auth.resource,
            issuer=external_auth.issuer,
            leeway=EXTERNAL_TOKEN_LEEWAY_SECONDS,
            options={"require": REQUIRED_CLAIMS},
        )
    except jwt.InvalidAudienceError as exc:
        raise InvalidExternalTokenError(
            "audience",
            token_audience=_verified_audience(token, key, external_auth),
        ) from exc
    except (jwt.PyJWTError, KeyError, TypeError, ValueError) as exc:
        raise InvalidExternalTokenError(_claim_failure_detail(exc)) from exc

    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject:
        raise InvalidExternalTokenError("subject")
    if subject not in external_auth.allowed_subjects:
        raise SubjectNotAllowedError(subject)

    scopes = _granted_scopes(claims)
    if not set(external_auth.required_scopes) <= scopes:
        raise InsufficientScopeError()
    return ExternalPrincipal(subject=subject, scopes=scopes)
