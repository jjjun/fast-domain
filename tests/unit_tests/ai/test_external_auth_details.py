"""Rejection details of the MCP external IdP verifier (log-only categories)."""

from __future__ import annotations

import base64
import json

import pytest

# The ai feature requires the optional `ai` extra (mcp): importing
# fast_domain.ai.api.* initializes the package that imports the MCP SDK.
pytest.importorskip("mcp")

from cryptography.hazmat.primitives.asymmetric import rsa

from fast_domain.ai.api.external_auth import (
    INVALID_TOKEN_DETAILS,
    InvalidExternalTokenError,
    SubjectNotAllowedError,
    UnverifiedBearer,
    classify_bearer,
    verify_external_token,
)
from fast_domain.ai.config import McpExternalAuthConfig
from fast_domain.testing import mock_external_idp

RESOURCE = "https://api.example.test/mcp"
# Fixed instants far from any run time (see test_external_auth.py).
LONG_EXPIRED = 1_000_000_000
FAR_FUTURE = 4_102_444_800


@pytest.fixture
def idp(monkeypatch):
    return mock_external_idp(monkeypatch, audience=RESOURCE)


@pytest.fixture
def external_auth(idp):
    return McpExternalAuthConfig(
        issuer=idp.issuer,
        jwks_url=idp.jwks_url,
        resource=RESOURCE,
        allowed_subjects=[idp.subject],
    )


def _other_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


# (detail, how to build the token from the idp handle)
DETAIL_CASES = [
    pytest.param("malformed", lambda idp: "not-a-jwt", id="malformed"),
    pytest.param(
        "algorithm", lambda idp: idp.mint(algorithm="RS384"), id="algorithm"
    ),
    pytest.param("kid", lambda idp: idp.mint(headers={"kid": None}), id="kid"),
    pytest.param(
        "unknown_kid",
        lambda idp: idp.mint(headers={"kid": "unknown-kid"}),
        id="unknown_kid",
    ),
    pytest.param(
        "signature", lambda idp: idp.mint(key=_other_key()), id="signature"
    ),
    pytest.param("expired", lambda idp: idp.mint(exp=LONG_EXPIRED), id="expired"),
    pytest.param(
        "not_yet_valid", lambda idp: idp.mint(nbf=FAR_FUTURE), id="not_yet_valid"
    ),
    pytest.param(
        "audience",
        lambda idp: idp.mint(aud="https://api.example.test/other"),
        id="audience",
    ),
    pytest.param("missing_claim", lambda idp: idp.mint(sub=None), id="missing_claim"),
    pytest.param("missing_claim", lambda idp: idp.mint(exp=None), id="missing_exp"),
    pytest.param("subject", lambda idp: idp.mint(sub=""), id="empty_subject"),
    pytest.param("subject", lambda idp: idp.mint(sub=42), id="non_string_subject"),
    # PyJWT checks the issuer itself; through the guard this never happens
    # because the unverified issuer already selected the external path.
    pytest.param(
        "other",
        lambda idp: idp.mint(iss="https://other.example.test/"),
        id="issuer_mismatch",
    ),
]


@pytest.mark.parametrize(("detail", "build"), DETAIL_CASES)
async def test_each_rejection_carries_its_detail(idp, external_auth, detail, build):
    with pytest.raises(InvalidExternalTokenError) as excinfo:
        await verify_external_token(build(idp), external_auth)

    assert excinfo.value.detail == detail
    assert excinfo.value.reason == "invalid_token"


def test_every_detail_is_produced_by_a_case():
    produced = {param.values[0] for param in DETAIL_CASES}

    assert produced == set(INVALID_TOKEN_DETAILS)


def test_default_detail_is_other():
    assert InvalidExternalTokenError().detail == "other"


# --- audience and subject values ----------------------------------------------


async def test_audience_rejection_carries_the_audience_of_a_verified_token(
    idp, external_auth
):
    token = idp.mint(aud="https://api.example.test/other")

    with pytest.raises(InvalidExternalTokenError) as excinfo:
        await verify_external_token(token, external_auth)

    assert excinfo.value.token_audience == "https://api.example.test/other"


async def test_audience_list_is_carried_as_is(idp, external_auth):
    token = idp.mint(aud=["https://a.example.test", "https://b.example.test"])

    with pytest.raises(InvalidExternalTokenError) as excinfo:
        await verify_external_token(token, external_auth)

    assert excinfo.value.detail == "audience"
    assert excinfo.value.token_audience == [
        "https://a.example.test",
        "https://b.example.test",
    ]


async def test_forged_token_with_an_odd_audience_is_a_signature_failure(
    idp, external_auth
):
    token = idp.mint(key=_other_key(), aud="https://forged.example.test/odd")

    with pytest.raises(InvalidExternalTokenError) as excinfo:
        await verify_external_token(token, external_auth)

    assert excinfo.value.detail == "signature"
    assert excinfo.value.token_audience is None


@pytest.mark.parametrize(
    "claims",
    [{"exp": LONG_EXPIRED}, {"nbf": FAR_FUTURE}],
    ids=["expired", "not_yet_valid"],
)
async def test_other_failures_carry_no_audience(idp, external_auth, claims):
    token = idp.mint(aud="https://api.example.test/other", **claims)

    with pytest.raises(InvalidExternalTokenError) as excinfo:
        await verify_external_token(token, external_auth)

    assert excinfo.value.token_audience is None


async def test_subject_rejection_carries_the_verified_subject(idp, external_auth):
    token = idp.mint(sub="idp|someone-else")

    with pytest.raises(SubjectNotAllowedError) as excinfo:
        await verify_external_token(token, external_auth)

    assert excinfo.value.subject == "idp|someone-else"
    assert excinfo.value.reason == "subject_not_allowed"


async def test_a_forged_token_never_reaches_the_subject_check(idp, external_auth):
    token = idp.mint(key=_other_key(), sub="idp|someone-else")

    with pytest.raises(InvalidExternalTokenError) as excinfo:
        await verify_external_token(token, external_auth)

    assert excinfo.value.detail == "signature"


# --- unrouted bearer values ---------------------------------------------------


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unsigned_token(claims: dict) -> str:
    header = {"alg": "RS256", "typ": "JWT", "kid": "k"}
    return ".".join(
        [
            _b64(json.dumps(header).encode()),
            _b64(json.dumps(claims).encode()),
            _b64(b"signature"),
        ]
    )


@pytest.mark.parametrize("token", ["opaque-token-value", "a.b.c", "", "x.y"])
def test_a_value_that_is_not_a_jwt_is_classified(token):
    assert classify_bearer(token) == UnverifiedBearer(is_jwt=False, issuer=None)


def test_a_jwt_with_a_string_issuer_is_classified_with_that_issuer(idp):
    token = idp.mint(iss="https://other.example.test/")

    assert classify_bearer(token) == UnverifiedBearer(
        is_jwt=True, issuer="https://other.example.test/"
    )


@pytest.mark.parametrize("iss", [None, ["https://idp.example.test/"], 7])
def test_a_jwt_without_a_string_issuer_is_classified_without_an_issuer(iss):
    claims = {"sub": "x"} if iss is None else {"sub": "x", "iss": iss}

    assert classify_bearer(_unsigned_token(claims)) == UnverifiedBearer(
        is_jwt=True, issuer=None
    )
