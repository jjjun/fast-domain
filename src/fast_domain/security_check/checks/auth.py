import os
import stat
from dataclasses import replace
from pathlib import Path

from fast_domain.auth.config import AuthConfig, AuthProductionConfigError
from fast_domain.auth.jwt import is_asymmetric_jwt_algorithm
from fast_domain.auth.normalization import normalize_role
from fast_domain.auth.ops import default_auth_key_id, default_key_paths
from fast_domain.config import config as fast_domain_config
from fast_domain.security_check.context import (
    SecurityCheckContext,
    SecurityCheckResult,
    fail_result,
    pass_result,
    warn_result,
)

AUTH_ENABLED_LABEL = "auth is enabled in production"
AUTH_KEY_FILES_LABEL = "auth key files"
AUTH_TENANT_MOUNTS_LABEL = "auth tenant mount isolation"
_TENANT_MOUNT_ERROR_MARKERS = (
    "tenant names must be unique",
    "base_path values must be unique",
    "effective audiences must be pairwise disjoint",
    "effective cookie_name values must be unique",
    "effective csrf_cookie_name values must be unique",
)


def _production_safety_error(
    exec_env: str | None, auth: AuthConfig | None = None
) -> str | None:
    try:
        (auth or fast_domain_config.auth).validate_production_safety(exec_env=exec_env)
    except AuthProductionConfigError as exc:
        return str(exc)
    return None


def check_auth_production_safety(
    ctx: SecurityCheckContext,
) -> list[SecurityCheckResult]:
    error = _production_safety_error(ctx.exec_env)
    if error:
        return [fail_result("auth production safety", error)]
    return [pass_result("auth production safety")]


def check_auth_flags(ctx: SecurityCheckContext) -> list[SecurityCheckResult]:
    if not ctx.is_prod:
        return []

    auth = fast_domain_config.auth
    safety_auth = auth if auth.enable else replace(auth, enable=True)
    error = _production_safety_error(ctx.exec_env, safety_auth) or ""
    results: list[SecurityCheckResult] = []
    if auth.enable:
        results.append(pass_result(AUTH_ENABLED_LABEL))
    else:
        results.append(
            fail_result(
                AUTH_ENABLED_LABEL,
                "config.auth.enable must be True so protected endpoints enforce admin access.",
            )
        )

    cookie_error = "config.auth.cookie_secure must be True in production"
    if cookie_error not in error:
        results.append(pass_result("auth.cookie_secure is True"))
    else:
        results.append(fail_result("auth.cookie_secure is True"))

    registration_error = "config.auth.allow_user_registration=True requires"
    if registration_error not in error:
        results.append(pass_result("allow_user_registration is False"))
    else:
        results.append(
            fail_result(
                "allow_user_registration is False",
                "Public registration must be disabled in production.",
            )
        )

    signup_role = (
        auth.google_signup_role
        if auth.google_signup_role is not None
        else auth.default_user_role
    )
    if auth.google_allow_signup:
        results.append(
            warn_result(
                "google_allow_signup is enabled",
                f"Effective Google signup role: {normalize_role(signup_role)}.",
            )
        )
    else:
        results.append(pass_result("google_allow_signup is disabled"))

    if auth.google_allow_signup_in_production:
        results.append(warn_result("google_allow_signup_in_production is enabled"))
    else:
        results.append(pass_result("google_allow_signup_in_production is disabled"))
    if auth.google_enable:
        results.append(
            warn_result(
                f"Google sign-in mount {auth.base_path}/google/id-token",
                "Signup: "
                f"{auth.google_allow_signup}; production opt-in: "
                f"{auth.google_allow_signup_in_production}; effective signup role: "
                f"{normalize_role(signup_role)}.",
            )
        )
    for profile in auth.google_signup_profiles:
        profile_role = profile.effective_signup_role(auth)
        results.append(
            warn_result(
                f"Google sign-in mount {profile.path}",
                "Signup: "
                f"{profile.allow_signup}; production opt-in: "
                f"{profile.allow_signup_in_production}; effective signup role: "
                f"{normalize_role(profile_role)}.",
            )
        )
    return results


def check_auth_tenant_mounts(ctx: SecurityCheckContext) -> list[SecurityCheckResult]:
    auth = fast_domain_config.auth
    if not auth.tenant_mounts:
        return [pass_result(AUTH_TENANT_MOUNTS_LABEL, "no tenant_mounts configured")]

    safety_auth = auth if auth.enable else replace(auth, enable=True)
    error = _production_safety_error(ctx.exec_env, safety_auth) or ""

    if not any(marker in error for marker in _TENANT_MOUNT_ERROR_MARKERS):
        return [pass_result(AUTH_TENANT_MOUNTS_LABEL)]
    if ctx.is_prod:
        return [fail_result(AUTH_TENANT_MOUNTS_LABEL, error)]
    return [warn_result(AUTH_TENANT_MOUNTS_LABEL, error)]


_IS_POSIX = os.name == "posix"


def _posix_mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def check_auth_key_files(ctx: SecurityCheckContext) -> list[SecurityCheckResult]:
    auth = fast_domain_config.auth
    algorithm = (auth.algorithm or "").upper()

    if not auth.enable or not is_asymmetric_jwt_algorithm(algorithm):
        return [
            pass_result(
                AUTH_KEY_FILES_LABEL,
                "skipped: auth.enable is False or algorithm is not RS*",
            )
        ]

    try:
        key_id = auth.key_id or default_auth_key_id(fast_domain_config)
        private_key_path, public_key_path = default_key_paths(
            fast_domain_config.data_path, key_id
        )
    except ValueError as exc:
        return [fail_result(AUTH_KEY_FILES_LABEL, str(exc))]

    missing = [path.name for path in (private_key_path, public_key_path) if not path.exists()]
    if missing:
        if auth.private_key and auth.public_key:
            return [
                warn_result(
                    AUTH_KEY_FILES_LABEL,
                    "key material is set inline on config.auth, not loaded from "
                    f"{', '.join(missing)}; file permission checks skipped",
                )
            ]
        missing_detail = f"missing key file(s): {', '.join(missing)}"
        if ctx.is_prod:
            return [fail_result(AUTH_KEY_FILES_LABEL, missing_detail)]
        return [
            warn_result(
                AUTH_KEY_FILES_LABEL,
                f"{missing_detail}; run auth.generate-rs256-keypair "
                "(FAIL in production)",
            )
        ]

    if "PRIVATE KEY-----" not in private_key_path.read_text(encoding="utf-8"):
        return [
            fail_result(
                AUTH_KEY_FILES_LABEL,
                f"{private_key_path.name} does not look like a PEM private key",
            )
        ]
    if "PUBLIC KEY-----" not in public_key_path.read_text(encoding="utf-8"):
        return [
            fail_result(
                AUTH_KEY_FILES_LABEL,
                f"{public_key_path.name} does not look like a PEM public key",
            )
        ]

    if not _IS_POSIX:
        return [
            pass_result(
                AUTH_KEY_FILES_LABEL,
                "file permission checks are skipped on non-POSIX platforms",
            )
        ]

    private_mode = _posix_mode(private_key_path)
    if private_mode & (stat.S_IRWXG | stat.S_IRWXO):
        return [
            fail_result(
                AUTH_KEY_FILES_LABEL,
                f"{private_key_path.name} must not be readable or writable by "
                f"group or other (mode {oct(private_mode)})",
            )
        ]

    public_mode = _posix_mode(public_key_path)
    if public_mode & (stat.S_IWGRP | stat.S_IWOTH):
        return [
            fail_result(
                AUTH_KEY_FILES_LABEL,
                f"{public_key_path.name} must not be writable by group or "
                f"other (mode {oct(public_mode)})",
            )
        ]

    return [pass_result(AUTH_KEY_FILES_LABEL)]
