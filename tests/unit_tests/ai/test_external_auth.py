"""Unit tests for MCP external IdP auth: config validation and token verification."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from types import SimpleNamespace

import httpx
import pytest

# The ai feature requires the optional `ai` extra (mcp): importing
# fast_domain.ai.api.* initializes the package that imports the MCP SDK.
pytest.importorskip("mcp")

from fast_domain.ai.api import validate_external_auth
from fast_domain.ai.api.external_auth import (
    ExternalPrincipal,
    InsufficientScopeError,
    InvalidExternalTokenError,
    SubjectNotAllowedError,
    UnverifiedBearer,
    VerificationUnavailableError,
    classify_bearer,
    verify_external_token,
)
from fast_domain.ai.api.protected_resource import (
    build_metadata,
    metadata_path,
    metadata_url,
)
from fast_domain.ai.config import McpExternalAuthConfig, external_auth_problems
from fast_domain.auth.config import AuthConfig
from fast_domain.testing import mock_external_idp

RESOURCE = "https://api.example.test/mcp"
# Fixed instants far from any run time. Parametrize ids are evaluated at
# collection, so a "now + N seconds" value would drift during a long run.
LONG_EXPIRED = 1_000_000_000  # 2001-09-09
FAR_FUTURE = 4_102_444_800  # 2100-01-01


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


def _b64(data: bytes) -> bytes:
    return base64.urlsafe_b64encode(data).rstrip(b"=")


def _unsigned_token(claims: dict) -> str:
    """Assemble a token PyJWT would refuse to encode (for example a list ``iss``)."""
    header = {"alg": "RS256", "typ": "JWT", "kid": "k"}
    return ".".join(
        [
            _b64(json.dumps(header).encode()).decode(),
            _b64(json.dumps(claims).encode()).decode(),
            _b64(b"signature").decode(),
        ]
    )


def _hs256_token(secret: bytes, claims: dict, kid: str) -> str:
    """Sign HS256 by hand: PyJWT refuses a PEM public key as an HMAC secret."""
    b64 = _b64
    header = {"alg": "HS256", "typ": "JWT", "kid": kid}
    signing_input = (
        b64(json.dumps(header).encode()) + b"." + b64(json.dumps(claims).encode())
    )
    signature = hmac.new(secret, signing_input, hashlib.sha256).digest()
    return (signing_input + b"." + b64(signature)).decode()


# --- verification ---------------------------------------------------------


async def test_valid_token_returns_subject_and_scopes(idp, external_auth):
    token = idp.mint(scope="read write")

    principal = await verify_external_token(token, external_auth)

    assert principal == ExternalPrincipal(
        subject=idp.subject, scopes=frozenset({"read", "write"})
    )
    assert idp.fetched_urls == [idp.jwks_url]


async def test_audience_list_containing_resource_is_accepted(idp, external_auth):
    token = idp.mint(aud=["https://idp.example.test/userinfo", RESOURCE])

    principal = await verify_external_token(token, external_auth)

    assert principal.subject == idp.subject


@pytest.mark.parametrize(
    "aud",
    [
        "https://api.example.test/other",
        "https://api.example.test/mcp/",
        ["https://idp.example.test/userinfo"],
        [],
        None,
    ],
)
async def test_audience_without_resource_is_invalid(idp, external_auth, aud):
    token = idp.mint(aud=aud)

    with pytest.raises(InvalidExternalTokenError):
        await verify_external_token(token, external_auth)


@pytest.mark.parametrize(
    "claims",
    [
        pytest.param({"iss": "https://idp.example.test"}, id="issuer-slash-differs"),
        pytest.param({"iss": "https://other.example.test/"}, id="wrong-issuer"),
        pytest.param({"iss": None}, id="missing-issuer"),
        pytest.param({"exp": LONG_EXPIRED}, id="expired"),
        pytest.param({"exp": None}, id="missing-exp"),
        pytest.param({"nbf": FAR_FUTURE}, id="nbf-beyond-leeway"),
        pytest.param({"sub": None}, id="missing-sub"),
        pytest.param({"sub": ""}, id="empty-sub"),
        pytest.param({"sub": 42}, id="non-string-sub"),
    ],
)
async def test_invalid_claims_are_rejected(idp, external_auth, claims):
    token = idp.mint(**claims)

    with pytest.raises(InvalidExternalTokenError):
        await verify_external_token(token, external_auth)


async def test_small_clock_skew_is_tolerated(idp, external_auth):
    now = int(time.time())
    token = idp.mint(exp=now - 30, nbf=now + 30)

    principal = await verify_external_token(token, external_auth)

    assert principal.subject == idp.subject


async def test_signature_from_another_key_is_invalid(idp, external_auth):
    from cryptography.hazmat.primitives.asymmetric import rsa

    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = idp.mint(key=other_key)

    with pytest.raises(InvalidExternalTokenError):
        await verify_external_token(token, external_auth)


@pytest.mark.parametrize("token", ["not-a-jwt", "a.b.c", ""])
async def test_malformed_token_is_invalid_without_fetch(idp, external_auth, token):
    with pytest.raises(InvalidExternalTokenError):
        await verify_external_token(token, external_auth)

    assert idp.fetched_urls == []


async def test_alg_none_is_invalid_without_fetch(idp, external_auth):
    token = idp.mint(algorithm="none", key="")

    with pytest.raises(InvalidExternalTokenError):
        await verify_external_token(token, external_auth)

    assert idp.fetched_urls == []


async def test_hs256_signed_with_public_key_is_invalid_without_fetch(
    idp, external_auth
):
    # Algorithm confusion: the public key PEM used as an HMAC secret.
    claims = {
        "iss": idp.issuer,
        "aud": RESOURCE,
        "sub": idp.subject,
        "exp": int(time.time()) + 300,
    }
    token = _hs256_token(
        idp.public_key_pem().encode(), claims, idp.default_kid
    )

    with pytest.raises(InvalidExternalTokenError):
        await verify_external_token(token, external_auth)

    assert idp.fetched_urls == []


async def test_algorithm_outside_configured_list_is_invalid_without_fetch(
    idp, external_auth
):
    token = idp.mint(algorithm="RS384")

    with pytest.raises(InvalidExternalTokenError):
        await verify_external_token(token, external_auth)

    assert idp.fetched_urls == []


async def test_configured_additional_algorithm_is_accepted(idp, external_auth):
    external_auth.algorithms = ["RS256", "PS256"]

    principal = await verify_external_token(
        idp.mint(algorithm="PS256"), external_auth
    )

    assert principal.subject == idp.subject


async def test_missing_kid_is_invalid_without_fetch(idp, external_auth):
    token = idp.mint(headers={"kid": None})

    with pytest.raises(InvalidExternalTokenError):
        await verify_external_token(token, external_auth)

    assert idp.fetched_urls == []


async def test_unknown_kid_forces_one_refresh_then_is_rate_limited(
    idp, external_auth
):
    await verify_external_token(idp.mint(), external_auth)
    assert len(idp.fetched_urls) == 1

    with pytest.raises(InvalidExternalTokenError):
        await verify_external_token(
            idp.mint(headers={"kid": "unknown-1"}), external_auth
        )
    assert len(idp.fetched_urls) == 2

    with pytest.raises(InvalidExternalTokenError):
        await verify_external_token(
            idp.mint(headers={"kid": "unknown-2"}), external_auth
        )
    assert len(idp.fetched_urls) == 2


async def test_rotated_key_is_accepted_after_refresh(idp, external_auth):
    await verify_external_token(idp.mint(), external_auth)

    new_kid = idp.add_key()
    principal = await verify_external_token(
        idp.mint(headers={"kid": new_kid}), external_auth
    )

    assert principal.subject == idp.subject
    assert len(idp.fetched_urls) == 2


async def test_jwks_fetch_error_is_unavailable(idp, external_auth):
    idp.fetch_error = httpx.ConnectError("idp down")

    with pytest.raises(VerificationUnavailableError):
        await verify_external_token(idp.mint(), external_auth)


@pytest.mark.parametrize("payload", [{}, {"keys": []}, {"keys": "x"}, "invalid"])
async def test_malformed_jwks_is_unavailable(idp, external_auth, payload):
    idp.jwks_payload = payload

    with pytest.raises(VerificationUnavailableError):
        await verify_external_token(idp.mint(), external_auth)


async def test_subject_outside_allowlist_is_not_allowed(idp, external_auth):
    token = idp.mint(sub="idp|someone-else")

    with pytest.raises(SubjectNotAllowedError):
        await verify_external_token(token, external_auth)


async def test_allowlist_is_an_exact_match(idp, external_auth):
    external_auth.allowed_subjects = [idp.subject.upper()]

    with pytest.raises(SubjectNotAllowedError):
        await verify_external_token(idp.mint(), external_auth)


async def test_only_subject_decides_authorization(idp, external_auth):
    token = idp.mint(
        email=f"{idp.subject}@example.test",
        roles=["admin"],
        permissions=["mcp:admin"],
        azp="client-id",
        sub="idp|someone-else",
    )

    with pytest.raises(SubjectNotAllowedError):
        await verify_external_token(token, external_auth)


async def test_invalid_token_is_reported_before_allowlist(idp, external_auth):
    token = idp.mint(sub="idp|someone-else", exp=int(time.time()) - 120)

    with pytest.raises(InvalidExternalTokenError):
        await verify_external_token(token, external_auth)


@pytest.mark.parametrize(
    "claims",
    [
        pytest.param({"scope": "mcp:read other"}, id="scope-string"),
        pytest.param({"scp": ["other", "mcp:read"]}, id="scp-list"),
        pytest.param({"scp": "other mcp:read"}, id="scp-string"),
        pytest.param({"scope": "other", "scp": ["mcp:read"]}, id="union"),
    ],
)
async def test_required_scope_is_satisfied(idp, external_auth, claims):
    external_auth.required_scopes = ["mcp:read"]

    principal = await verify_external_token(idp.mint(**claims), external_auth)

    assert "mcp:read" in principal.scopes


@pytest.mark.parametrize(
    "claims",
    [
        pytest.param({}, id="no-scope-claim"),
        pytest.param({"scope": "other"}, id="other-scope"),
        pytest.param({"scp": ["other"]}, id="scp-other"),
        pytest.param({"scope": 5, "scp": {"mcp:read": True}}, id="wrong-types"),
    ],
)
async def test_missing_required_scope_is_insufficient(idp, external_auth, claims):
    external_auth.required_scopes = ["mcp:read"]

    with pytest.raises(InsufficientScopeError):
        await verify_external_token(idp.mint(**claims), external_auth)


async def test_every_required_scope_must_be_granted(idp, external_auth):
    external_auth.required_scopes = ["mcp:read", "mcp:write"]

    with pytest.raises(InsufficientScopeError):
        await verify_external_token(idp.mint(scope="mcp:read"), external_auth)
    principal = await verify_external_token(
        idp.mint(scope="mcp:read mcp:write"), external_auth
    )
    assert principal.scopes == {"mcp:read", "mcp:write"}


async def test_no_required_scopes_skips_the_scope_check(idp, external_auth):
    principal = await verify_external_token(idp.mint(), external_auth)

    assert principal.scopes == frozenset()


# --- unverified bearer classification ---------------------------------------


def test_classify_bearer_reads_the_unverified_issuer(idp):
    assert classify_bearer(idp.mint()) == UnverifiedBearer(
        is_jwt=True, issuer=idp.issuer
    )
    # Selection only: an expired or wrongly signed token still reveals its iss.
    assert classify_bearer(idp.mint(exp=int(time.time()) - 3600)) == UnverifiedBearer(
        is_jwt=True, issuer=idp.issuer
    )


@pytest.mark.parametrize("token", ["", "opaque-token", "a.b.c", "x" * 64])
def test_classify_bearer_marks_a_non_jwt(token):
    assert classify_bearer(token) == UnverifiedBearer(is_jwt=False, issuer=None)


def test_classify_bearer_ignores_a_non_string_issuer(idp):
    expected = UnverifiedBearer(is_jwt=True, issuer=None)

    assert (
        classify_bearer(_unsigned_token({"iss": ["https://idp.example.test/"]}))
        == expected
    )
    assert classify_bearer(idp.mint(iss=None)) == expected


# --- config validation ------------------------------------------------------


def _valid_config(**overrides) -> McpExternalAuthConfig:
    values = {
        "issuer": "https://idp.example.test/",
        "jwks_url": "https://idp.example.test/.well-known/jwks.json",
        "resource": RESOURCE,
        "allowed_subjects": ["idp|operator"],
    }
    values.update(overrides)
    return McpExternalAuthConfig(**values)


def _problems(cfg, *, auth_issuer=None, allow_http_loopback=False):
    return cfg.validate(
        auth_issuer=auth_issuer, allow_http_loopback=allow_http_loopback
    )


def test_valid_config_has_no_problems():
    assert _problems(_valid_config()) == []
    assert _problems(
        _valid_config(
            required_scopes=["mcp:read"],
            scopes_supported=["mcp:read", "offline_access"],
            algorithms=["RS256", "PS512"],
            jwks_cache_seconds=60,
        ),
        auth_issuer="https://api.example.test/auth",
    ) == []


def test_default_config_is_invalid_and_reports_every_problem():
    problems = _problems(McpExternalAuthConfig())

    text = " ".join(problems)
    for name in ("issuer", "jwks_url", "resource", "allowed_subjects"):
        assert name in text
    assert len(problems) >= 4


@pytest.mark.parametrize("field", ["issuer", "jwks_url"])
@pytest.mark.parametrize(
    "value",
    [
        "",
        "idp.example.test/",
        "http://idp.example.test/",
        "http://localhost/",
        "ftp://idp.example.test/",
        "https://",
        "https://idp.example.test/#fragment",
        "https://idp.example.test/#",
        "https://idp.example.test:notaport/",
        "https://idp.example.test/ spaced",
        'https://idp.example.test/"quoted',
    ],
)
def test_issuer_and_jwks_url_must_be_https_without_fragment(field, value):
    problems = _problems(_valid_config(**{field: value}))

    assert any(problem.startswith(field) for problem in problems)


@pytest.mark.parametrize(
    "value",
    [
        "http://api.example.test/mcp",
        "https://api.example.test/mcp?x=1",
        "https://api.example.test/mcp?",
        "https://api.example.test/mcp#fragment",
        "https://api.example.test",
        "https://api.example.test/",
        "/mcp",
        "",
    ],
)
def test_resource_must_be_https_with_path_and_without_query_or_fragment(value):
    problems = _problems(_valid_config(resource=value))

    assert any(problem.startswith("resource") for problem in problems)


@pytest.mark.parametrize(
    "resource",
    [
        "http://localhost:8110/mcp",
        "http://127.0.0.1:8110/mcp",
        "http://[::1]:8110/mcp",
    ],
)
def test_resource_may_use_http_on_loopback_outside_production(resource):
    cfg = _valid_config(resource=resource)

    assert _problems(cfg, allow_http_loopback=True) == []
    assert any(
        problem.startswith("resource")
        for problem in _problems(cfg, allow_http_loopback=False)
    )


def test_resource_http_on_non_loopback_is_never_accepted():
    cfg = _valid_config(resource="http://api.example.test/mcp")

    assert _problems(cfg, allow_http_loopback=True)


@pytest.mark.parametrize("field", ["issuer", "jwks_url"])
@pytest.mark.parametrize("allow_http_loopback", [True, False])
def test_issuer_and_jwks_url_never_accept_http_on_loopback(field, allow_http_loopback):
    cfg = _valid_config(**{field: "http://localhost:8110/"})

    problems = _problems(cfg, allow_http_loopback=allow_http_loopback)

    # The loopback exception belongs to ``resource`` only, so the message must
    # not suggest that this field accepts http outside production.
    assert problems == [f"{field} must be an absolute https URL without a fragment"]


def test_issuer_must_differ_from_the_fast_domain_issuer():
    cfg = _valid_config()

    problems = _problems(cfg, auth_issuer=cfg.issuer)

    assert any("access_token_issuer" in problem for problem in problems)
    # Exact string comparison: no trailing-slash normalization.
    assert _problems(cfg, auth_issuer="https://idp.example.test") == []


@pytest.mark.parametrize(
    "subjects",
    [[], [""], [" idp|operator"], ["idp|operator "], [1], "idp|operator", None],
)
def test_allowed_subjects_must_be_non_empty_clean_strings(subjects):
    problems = _problems(_valid_config(allowed_subjects=subjects))

    assert any(problem.startswith("allowed_subjects") for problem in problems)


@pytest.mark.parametrize(
    "algorithms",
    [[], ["none"], ["HS256"], ["RS256", "HS512"], ["ES256"], ["rs256"], "RS256", [1]],
)
def test_algorithms_must_be_a_non_empty_rsa_subset(algorithms):
    problems = _problems(_valid_config(algorithms=algorithms))

    assert any(problem.startswith("algorithms") for problem in problems)


@pytest.mark.parametrize("field", ["required_scopes", "scopes_supported"])
@pytest.mark.parametrize(
    "scopes", [[""], ["a b"], ["a\tb"], ['a"b'], ["a\\b"], [5], "mcp:read"]
)
def test_scope_entries_must_be_non_empty_without_whitespace(field, scopes):
    problems = _problems(_valid_config(**{field: scopes}))

    assert any(problem.startswith(field) for problem in problems)


@pytest.mark.parametrize("seconds", [0, -1, 1.5, "60", None, True])
def test_jwks_cache_seconds_must_be_a_positive_integer(seconds):
    problems = _problems(_valid_config(jwks_cache_seconds=seconds))

    assert any(problem.startswith("jwks_cache_seconds") for problem in problems)


def test_validate_external_auth_raises_listing_every_problem():
    cfg = SimpleNamespace(exec_env="dev", auth=AuthConfig())

    with pytest.raises(RuntimeError) as exc_info:
        validate_external_auth(cfg, McpExternalAuthConfig())

    message = str(exc_info.value)
    assert message.startswith("Invalid config.ai.external_auth")
    for name in ("issuer", "jwks_url", "resource", "allowed_subjects"):
        assert name in message


def test_validate_external_auth_allows_loopback_http_only_outside_production():
    external_auth = _valid_config(resource="http://localhost:8110/mcp")

    validate_external_auth(
        SimpleNamespace(exec_env="dev", auth=AuthConfig()), external_auth
    )
    with pytest.raises(RuntimeError, match="resource"):
        validate_external_auth(
            SimpleNamespace(exec_env="prod", auth=AuthConfig()), external_auth
        )


def test_validate_external_auth_compares_with_the_auth_issuer():
    external_auth = _valid_config()
    cfg = SimpleNamespace(
        exec_env="dev", auth=AuthConfig(access_token_issuer=external_auth.issuer)
    )

    with pytest.raises(RuntimeError, match="access_token_issuer"):
        validate_external_auth(cfg, external_auth)


def test_external_auth_problems_accepts_http_loopback_outside_production():
    external_auth = _valid_config(resource="http://localhost:8110/mcp")
    cfg = SimpleNamespace(exec_env="dev", auth=AuthConfig())

    assert external_auth_problems(cfg, external_auth) == []


def test_external_auth_problems_rejects_http_loopback_in_production():
    external_auth = _valid_config(resource="http://localhost:8110/mcp")
    cfg = SimpleNamespace(exec_env="prod", auth=AuthConfig())

    problems = external_auth_problems(cfg, external_auth)

    assert any(problem.startswith("resource") for problem in problems)


def test_external_auth_problems_reports_the_auth_issuer_collision():
    external_auth = _valid_config()
    cfg = SimpleNamespace(
        exec_env="dev", auth=AuthConfig(access_token_issuer=external_auth.issuer)
    )

    assert external_auth_problems(cfg, external_auth) == [
        "issuer must differ from config.auth.access_token_issuer"
    ]


@pytest.mark.parametrize(
    ("resource", "path", "origin"),
    [
        ("https://api.example.test/mcp", "/mcp", "https://api.example.test"),
        (
            "https://api.example.test/tools/v1/mcp",
            "/tools/v1/mcp",
            "https://api.example.test",
        ),
        ("https://api.example.test/mcp/", "/mcp/", "https://api.example.test"),
        (
            "https://API.Example.TEST:8443/Tools/MCP",
            "/Tools/MCP",
            "https://api.example.test:8443",
        ),
        ("HTTPS://Api.Example.Test/mcp", "/mcp", "https://api.example.test"),
        ("http://127.0.0.1:8110/mcp", "/mcp", "http://127.0.0.1:8110"),
    ],
)
def test_resource_path_and_origin_are_read_from_the_resource(resource, path, origin):
    cfg = _valid_config(resource=resource)

    assert cfg.resource_path == path
    assert cfg.resource_origin == origin


def test_resource_path_and_origin_are_properties_not_fields():
    cfg = _valid_config()

    assert "resource_path" not in repr(cfg)
    assert "resource_origin" not in repr(cfg)
    assert cfg == _valid_config()
    with pytest.raises(AttributeError):
        cfg.resource_path = "/other"
    with pytest.raises(AttributeError):
        cfg.resource_origin = "https://other.example.test"
    with pytest.raises(TypeError):
        _valid_config(resource_path="/other")


# --- protected resource metadata -------------------------------------------


def test_metadata_path_and_url_follow_the_resource_path():
    cfg = _valid_config(resource="https://api.example.test:8443/tools/mcp")

    assert metadata_path(cfg) == "/.well-known/oauth-protected-resource/tools/mcp"
    assert metadata_url(cfg) == (
        "https://api.example.test:8443"
        "/.well-known/oauth-protected-resource/tools/mcp"
    )


def test_metadata_url_keeps_the_case_of_the_configured_host():
    cfg = _valid_config(resource="https://API.Example.TEST:8443/mcp")

    assert cfg.resource_origin == "https://api.example.test:8443"
    assert metadata_url(cfg) == (
        "https://API.Example.TEST:8443/.well-known/oauth-protected-resource/mcp"
    )


def test_metadata_body_publishes_four_fields():
    cfg = _valid_config(required_scopes=["mcp:read"])

    assert build_metadata(cfg) == {
        "resource": RESOURCE,
        "authorization_servers": ["https://idp.example.test/"],
        "bearer_methods_supported": ["header"],
        "scopes_supported": ["mcp:read"],
    }


def test_metadata_scopes_supported_override_and_omission():
    assert "scopes_supported" not in build_metadata(_valid_config())
    assert build_metadata(
        _valid_config(required_scopes=["a"], scopes_supported=["a", "offline_access"])
    )["scopes_supported"] == ["a", "offline_access"]
    assert "scopes_supported" not in build_metadata(
        _valid_config(required_scopes=["a"], scopes_supported=[])
    )
