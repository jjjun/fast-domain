"""Auth JWT diagnostics: RS*/HS* checks, issuer/audience checks, and online JWKS checks."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from jwt import PyJWTError

from fast_domain.auth.config import DEFAULT_AUTH_SECRET_KEY
from fast_domain.auth.jwt import is_asymmetric_jwt_algorithm, public_key_to_jwk
from fast_domain.auth.normalization import normalize_role
from fast_domain.auth.ops.keys import default_auth_key_dir, default_auth_key_id

PRIVATE_MATERIAL_FIELDS = {"d", "p", "q", "dp", "dq", "qi", "oth"}


@dataclass(frozen=True)
class Diagnostic:
    level: str
    name: str
    message: str


def run_auth_doctor(
    config: Any,
    *,
    expected_issuer: str | None = None,
    expected_audience: str | None = None,
    base_url: str | None = None,
    timeout_seconds: float = 5.0,
) -> list[Diagnostic]:
    auth = config.auth
    diagnostics: list[Diagnostic] = []
    algorithm = (auth.algorithm or "").upper()
    is_asymmetric = is_asymmetric_jwt_algorithm(algorithm)
    is_production = auth.is_production_env(config.exec_env)
    google_signup_role = (
        auth.google_signup_role
        if auth.google_signup_role is not None
        else auth.default_user_role
    )

    _add(
        diagnostics,
        "ok" if auth.enable else "warn",
        "auth_enabled",
        "auth is enabled" if auth.enable else "auth is disabled",
    )
    _add(diagnostics, "ok", "algorithm", f"algorithm is {auth.algorithm}")
    _add(
        diagnostics,
        "warn" if auth.google_allow_signup else "ok",
        "google_allow_signup",
        (
            "Google account signup is enabled with effective role "
            f"{normalize_role(google_signup_role)} at "
            f"{auth.base_path}/google/id-token; production opt-in is "
            f"{auth.google_allow_signup_in_production}"
            if auth.google_allow_signup
            else (
                "Google account signup is disabled at "
                f"{auth.base_path}/google/id-token; effective role is "
                f"{normalize_role(google_signup_role)}; production opt-in is "
                f"{auth.google_allow_signup_in_production}"
            )
        ),
    )
    for profile in auth.google_signup_profiles:
        profile_role = profile.effective_signup_role(auth)
        _add(
            diagnostics,
            "warn" if profile.allow_signup else "ok",
            f"google_signup_mount {profile.path}",
            (
                "Google account signup is enabled with effective role "
                f"{normalize_role(profile_role)}; production opt-in is "
                f"{profile.allow_signup_in_production}"
                if profile.allow_signup
                else (
                    "Google account signup is disabled with effective role "
                    f"{normalize_role(profile_role)}; production opt-in is "
                    f"{profile.allow_signup_in_production}"
                )
            ),
        )

    if is_asymmetric:
        _add(
            diagnostics,
            "ok" if auth.private_key else "fail",
            "private_key",
            "private key is configured" if auth.private_key else "RS* algorithm requires private_key",
        )
        _add(
            diagnostics,
            "ok" if auth.public_key else "fail",
            "public_key",
            "public key is configured" if auth.public_key else "RS* algorithm requires public_key",
        )
        _add(
            diagnostics,
            "fail" if auth.secret_key in (None, DEFAULT_AUTH_SECRET_KEY) else "ok",
            "secret_key",
            "RS* deployments still require a project-specific secret_key as the HMAC "
            "secret for password-reset and verification tokens"
            if auth.secret_key in (None, DEFAULT_AUTH_SECRET_KEY)
            else "project-specific secret_key is configured",
        )
        _add(
            diagnostics,
            "ok" if auth.jwks_enabled else "fail",
            "jwks_enabled",
            "JWKS endpoint is enabled" if auth.jwks_enabled else "RS* algorithm should enable JWKS endpoint",
        )
        _add(
            diagnostics,
            "ok" if auth.key_id else "warn",
            "key_id",
            f"key_id is {auth.key_id}" if auth.key_id else "key_id is missing",
        )
        if auth.public_key:
            _add_jwks_material_diagnostic(diagnostics, auth.public_key, auth.algorithm, auth.key_id)
        if not auth.private_key or not auth.public_key:
            _add_key_generation_hint(diagnostics, config)
    else:
        _add(
            diagnostics,
            "warn",
            "hs_algorithm",
            "production should prefer RS256/JWKS for external client verification"
            if is_production
            else (
                "HS* algorithm is allowed for simple single-service setups; "
                "RS256/JWKS is recommended when other services or runtimes verify tokens"
            ),
        )
        uses_default_secret = auth.secret_key in (None, DEFAULT_AUTH_SECRET_KEY)
        _add(
            diagnostics,
            "fail" if uses_default_secret else "ok",
            "secret_key",
            "HS* algorithm requires a project-specific secret_key in every environment"
            if uses_default_secret
            else "project-specific secret_key is configured",
        )
        _add_key_generation_hint(diagnostics, config)

    if expected_issuer is not None:
        _add(
            diagnostics,
            "ok" if auth.access_token_issuer == expected_issuer else "fail",
            "issuer",
            f"issuer matches {expected_issuer}"
            if auth.access_token_issuer == expected_issuer
            else f"issuer mismatch: expected {expected_issuer}, configured {auth.access_token_issuer}",
        )
    elif auth.access_token_issuer:
        _add(diagnostics, "ok", "issuer", f"issuer is {auth.access_token_issuer}")
    else:
        _add(diagnostics, "warn", "issuer", "issuer is not configured")

    if expected_audience is not None:
        configured_audiences = _audience_values(auth.access_token_audience)
        _add(
            diagnostics,
            "ok" if expected_audience in configured_audiences else "fail",
            "audience",
            f"audience includes {expected_audience}"
            if expected_audience in configured_audiences
            else f"audience mismatch: expected {expected_audience}, configured {auth.access_token_audience}",
        )
    elif auth.access_token_audience:
        _add(diagnostics, "ok", "audience", f"audience is {auth.access_token_audience}")
    else:
        _add(diagnostics, "warn", "audience", "audience is not configured")

    if is_production:
        _add(
            diagnostics,
            "ok" if auth.cookie_secure else "fail",
            "cookie_secure",
            "production cookie_secure is true" if auth.cookie_secure else "production cookie_secure must be true",
        )
        _add(
            diagnostics,
            "ok" if not auth.allow_user_registration or auth.allow_user_registration_in_production else "fail",
            "registration",
            "production registration setting is explicit"
            if not auth.allow_user_registration or auth.allow_user_registration_in_production
            else "production public registration requires explicit opt-in",
        )
        _add(
            diagnostics,
            "ok"
            if not auth.google_allow_signup or auth.google_allow_signup_in_production
            else "fail",
            "google_signup",
            "production Google signup setting is explicit"
            if not auth.google_allow_signup or auth.google_allow_signup_in_production
            else "production Google signup requires explicit opt-in",
        )
        for profile in auth.google_signup_profiles:
            _add(
                diagnostics,
                "ok"
                if not profile.allow_signup
                or profile.allow_signup_in_production
                else "fail",
                f"google_signup {profile.path}",
                "production Google signup setting is explicit"
                if not profile.allow_signup
                or profile.allow_signup_in_production
                else "production Google signup requires explicit opt-in",
            )

    if base_url:
        diagnostics.append(_check_online_jwks(base_url, auth.jwks_path, timeout_seconds))

    return diagnostics


def format_diagnostics(diagnostics: list[Diagnostic]) -> list[str]:
    return [f"[{item.level}] {item.name}: {item.message}" for item in diagnostics]


def _add(diagnostics: list[Diagnostic], level: str, name: str, message: str) -> None:
    diagnostics.append(Diagnostic(level=level, name=name, message=message))


def _add_key_generation_hint(diagnostics: list[Diagnostic], config: Any) -> None:
    try:
        key_dir = default_auth_key_dir(config)
    except ValueError:
        key_dir = None

    key_id = default_auth_key_id(config)
    message = (
        "run `uv run invoke auth.generate-rs256-keypair` "
        f"to create RS256 keys with key_id {key_id}"
    )
    if key_dir is not None:
        message = f"{message} under {key_dir}"
    _add(diagnostics, "hint", "generate_rs256_keypair", message)


def _add_jwks_material_diagnostic(
    diagnostics: list[Diagnostic],
    public_key: str,
    algorithm: str,
    key_id: str | None,
) -> None:
    try:
        jwk = public_key_to_jwk(public_key, algorithm=algorithm, key_id=key_id)
    except (PyJWTError, ValueError, TypeError) as exc:
        _add(diagnostics, "fail", "jwks_material", f"public key cannot be converted to JWK: {type(exc).__name__}")
        return

    leaked_fields = sorted(PRIVATE_MATERIAL_FIELDS.intersection(jwk))
    _add(
        diagnostics,
        "fail" if leaked_fields else "ok",
        "jwks_material",
        f"JWKS contains private material fields: {', '.join(leaked_fields)}"
        if leaked_fields
        else "JWKS public key material does not contain private fields",
    )


def _check_online_jwks(base_url: str, jwks_path: str, timeout_seconds: float) -> Diagnostic:
    url = f"{base_url.rstrip('/')}/{jwks_path.lstrip('/')}"
    try:
        with urllib.request.urlopen(url, timeout=timeout_seconds) as response:
            status_code = response.getcode()
            body = response.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return Diagnostic("fail", "jwks_endpoint", f"JWKS endpoint check failed: {type(exc).__name__}")

    if status_code != 200:
        return Diagnostic("fail", "jwks_endpoint", f"JWKS endpoint returned HTTP {status_code}")

    try:
        payload = json.loads(body.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return Diagnostic("fail", "jwks_endpoint", "JWKS endpoint did not return JSON")

    keys = payload.get("keys")
    if not isinstance(keys, list) or not keys:
        return Diagnostic("fail", "jwks_endpoint", "JWKS endpoint returned no keys")

    for key in keys:
        if isinstance(key, dict) and PRIVATE_MATERIAL_FIELDS.intersection(key):
            return Diagnostic("fail", "jwks_endpoint", "JWKS endpoint returned private material")

    return Diagnostic("ok", "jwks_endpoint", f"JWKS endpoint returned {len(keys)} public key(s)")


def _audience_values(audience: str | list[str] | tuple[str, ...]) -> list[str]:
    if isinstance(audience, str):
        return [audience]
    return list(audience)
