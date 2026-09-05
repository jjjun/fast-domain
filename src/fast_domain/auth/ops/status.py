"""Effective auth JWT status reporting (safe to print: no secret material)."""

from __future__ import annotations

from typing import Any

from fast_domain.auth.config import DEFAULT_AUTH_SECRET_KEY
from fast_domain.auth.normalization import normalize_role
from fast_domain.auth.ops.keys import (
    _key_id_segment,
    _project_name,
    default_auth_key_dir,
    default_auth_key_id,
    get_public_key_fingerprint,
)


def default_auth_issuer(config: Any) -> str:
    return f"{_key_id_segment(_project_name(config))}-api"


def default_auth_audience(config: Any) -> str:
    return f"{_key_id_segment(_project_name(config))}-client"


def default_auth_package_name(config: Any) -> str:
    return str(getattr(config, "package_name", None) or _project_name(config))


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
        profile_role = profile.effective_signup_role(auth)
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


def format_status_lines(status: dict[str, Any]) -> list[str]:
    return [f"{key} = {_format_value(value)}" for key, value in status.items()]


def _format_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "missing"
    return str(value)
