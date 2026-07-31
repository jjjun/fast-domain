"""Operational helpers for auth JWT configuration and keys."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt import PyJWTError

from fast_domain.auth.config import DEFAULT_AUTH_SECRET_KEY
from fast_domain.auth.jwt import is_asymmetric_jwt_algorithm, public_key_to_jwk
from fast_domain.auth.normalization import normalize_role

PRIVATE_MATERIAL_FIELDS = {"d", "p", "q", "dp", "dq", "qi", "oth"}


@dataclass(frozen=True)
class Diagnostic:
    level: str
    name: str
    message: str


@dataclass(frozen=True)
class KeyPairResult:
    private_key_path: Path
    public_key_path: Path
    key_id: str


def default_auth_key_dir(config: Any) -> Path:
    if not config.data_path:
        raise ValueError("config.data_path is not configured")
    return Path(config.data_path) / "secrets" / "auth"


def default_auth_key_id(config: Any, *, now: datetime | None = None) -> str:
    timestamp = now or datetime.now(timezone.utc)
    project_name = _project_name(config)
    exec_env = getattr(config, "exec_env", None) or "dev"
    return (
        f"{_key_id_segment(project_name)}-"
        f"{_key_id_segment(exec_env)}-"
        f"rs256-{timestamp:%Y-%m}"
    )


def default_auth_issuer(config: Any) -> str:
    return f"{_key_id_segment(_project_name(config))}-api"


def default_auth_audience(config: Any) -> str:
    return f"{_key_id_segment(_project_name(config))}-client"


def default_auth_package_name(config: Any) -> str:
    return str(getattr(config, "package_name", None) or _project_name(config))


def get_public_key_fingerprint(public_key: str | None) -> str | None:
    if not public_key:
        return None

    try:
        jwk = public_key_to_jwk(public_key, algorithm="RS256", key_id=None)
    except (PyJWTError, ValueError, TypeError):
        return None

    material = json.dumps(
        {"kty": jwk.get("kty"), "n": jwk.get("n"), "e": jwk.get("e")},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def build_auth_status(config: Any) -> dict[str, Any]:
    auth = config.auth
    fingerprint = get_public_key_fingerprint(auth.public_key)
    recommended_key_dir = default_auth_key_dir(config) if config.data_path else None
    google_signup_role = (
        auth.google_signup_role
        if auth.google_signup_role is not None
        else auth.default_user_role
    )
    google_signup_mounts = []
    if auth.google_enable:
        google_signup_mounts.append(
            {
                "path": f"{auth.base_path}/google/id-token",
                "allow_signup": auth.google_allow_signup,
                "allow_signup_in_production": auth.google_allow_signup_in_production,
                "effective_signup_role": normalize_role(google_signup_role),
            }
        )
    for profile in auth.google_signup_profiles:
        profile_role = (
            profile.signup_role
            if profile.signup_role is not None
            else auth.default_user_role
        )
        google_signup_mounts.append(
            {
                "path": profile.path,
                "allow_signup": profile.allow_signup,
                "allow_signup_in_production": profile.allow_signup_in_production,
                "effective_signup_role": normalize_role(profile_role),
            }
        )

    return {
        "exec_env": config.exec_env,
        "auth_enabled": auth.enable,
        "algorithm": auth.algorithm,
        "issuer": auth.access_token_issuer,
        "audience": auth.access_token_audience,
        "include_iat": auth.access_token_include_iat,
        "include_role": auth.access_token_include_role,
        "jwks_enabled": auth.jwks_enabled,
        "jwks_path": auth.jwks_path,
        "key_id": auth.key_id,
        "has_private_key": bool(auth.private_key),
        "has_public_key": bool(auth.public_key),
        "has_secret_key": bool(auth.secret_key),
        "uses_default_secret": auth.secret_key in (None, DEFAULT_AUTH_SECRET_KEY),
        "public_key_fingerprint_sha256": fingerprint,
        "recommended_algorithm_for_new_integrations": "RS256",
        "recommendation": (
            "Use RS256/JWKS when tokens are verified by other services, "
            "BFFs, gateways, or external runtimes"
        ),
        "recommended_key_dir": recommended_key_dir,
        "recommended_key_id": default_auth_key_id(config),
        "recommended_issuer": default_auth_issuer(config),
        "recommended_audience": default_auth_audience(config),
        "cookie_secure": auth.cookie_secure,
        "allow_user_registration": auth.allow_user_registration,
        "allow_user_registration_in_production": auth.allow_user_registration_in_production,
        "google_allow_signup": auth.google_allow_signup,
        "google_allow_signup_in_production": auth.google_allow_signup_in_production,
        "google_signup_effective_role": normalize_role(google_signup_role),
        "google_signup_mounts": google_signup_mounts,
    }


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
        profile_role = (
            profile.signup_role
            if profile.signup_role is not None
            else auth.default_user_role
        )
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


def generate_rs256_keypair(
    *,
    out_dir: Path,
    key_id: str | None = None,
    force: bool = False,
    key_size: int = 2048,
) -> KeyPairResult:
    resolved_key_id = key_id or f"auth-rs256-{datetime.now(timezone.utc):%Y-%m}"
    private_key_path = out_dir / f"{resolved_key_id}-private.pem"
    public_key_path = out_dir / f"{resolved_key_id}-public.pem"

    existing = [path for path in (private_key_path, public_key_path) if path.exists()]
    if existing and not force:
        names = ", ".join(path.name for path in existing)
        raise FileExistsError(f"Refusing to overwrite existing key file(s): {names}")

    out_dir.mkdir(parents=True, exist_ok=True)
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=key_size)
    private_bytes = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_bytes = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    private_key_path.write_bytes(private_bytes)
    public_key_path.write_bytes(public_bytes)
    _restrict_private_key_permissions(private_key_path)

    return KeyPairResult(
        private_key_path=private_key_path,
        public_key_path=public_key_path,
        key_id=resolved_key_id,
    )


def format_hook_config_snippet(
    result: KeyPairResult,
    *,
    issuer: str | None,
    audience: str | None,
    use_default_key_dir: bool = True,
) -> list[str]:
    key_dir_line = (
        '    key_dir = Path(config.data_path) / "secrets" / "auth"'
        if use_default_key_dir
        else f'    key_dir = Path("{result.private_key_path.parent.as_posix()}")'
    )
    return [
        "def apply_auth_rs256_config(config):",
        f'    key_id = "{result.key_id}"',
        key_dir_line,
        '    private_key_path = key_dir / f"{key_id}-private.pem"',
        '    public_key_path = key_dir / f"{key_id}-public.pem"',
        "",
        "    if not private_key_path.exists() or not public_key_path.exists():",
        "        return",
        "",
        "    config.auth.enable = True",
        '    config.auth.algorithm = "RS256"',
        '    config.auth.private_key = private_key_path.read_text(encoding="utf-8")',
        '    config.auth.public_key = public_key_path.read_text(encoding="utf-8")',
        "    config.auth.key_id = key_id",
        f'    config.auth.access_token_issuer = "{issuer}"',
        f'    config.auth.access_token_audience = "{audience}"',
        "    config.auth.jwks_enabled = True",
    ]


def format_hook_config_call_snippet(*, package_name: str) -> list[str]:
    return [
        "def hook_config(config):",
        "    ...",
        f'    if config.package_name == "{package_name}":',
        "        apply_auth_rs256_config(config)",
        "    return config",
    ]


def format_status_lines(status: dict[str, Any]) -> list[str]:
    return [f"{key} = {_format_value(value)}" for key, value in status.items()]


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


def _format_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "missing"
    return str(value)


def _key_id_segment(value: Any) -> str:
    segment = re.sub(r"[^A-Za-z0-9_-]+", "-", str(value).strip().lower())
    segment = re.sub(r"-{2,}", "-", segment).strip("-_")
    return segment or "auth"


def _project_name(config: Any) -> str:
    return (
        getattr(config, "project_name", None)
        or getattr(config, "package_name", None)
        or "auth"
    )


def _restrict_private_key_permissions(path: Path) -> None:
    if os.name == "nt":
        return
    path.chmod(stat.S_IRUSR | stat.S_IWUSR)
