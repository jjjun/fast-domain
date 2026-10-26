import os
import stat
from dataclasses import replace
from pathlib import Path

from fast_domain.auth.config import AuthConfig, AuthProductionConfigError
from fast_domain.auth.normalization import normalize_role
from fast_domain.auth.validation import collect_auth_config_issues
from fast_domain.config import config as fast_domain_config
from fast_domain.optional_dependencies import extra_is_available
from fast_domain.security_check.context import (
    SecurityCheckContext,
    SecurityCheckResult,
    fail_result,
    pass_result,
    warn_result,
)

AUTH_ENABLED_LABEL = "auth is enabled in production"
AUTH_FLAGS_LABEL = "auth flags"
AUTH_KEY_FILES_LABEL = "auth key files"
AUTH_TENANT_MOUNTS_LABEL = "auth tenant mount isolation"
REGISTRATION_RATE_LIMIT_LABEL = "registration rate limit is enabled for public registration"

AUTH_VALIDATION_FAILURES = {
    "csrf_disabled_with_cookie_auth": (
        "auth.csrf_enabled is True for cookie authentication",
        "Production cookie authentication requires CSRF protection.",
    ),
    "secret_key_required": (
        "auth.secret_key is configured",
        "Set a non-blank project-specific config.auth.secret_key.",
    ),
    "secret_key_too_short": (
        "auth.secret_key is at least 32 bytes for HS* algorithms",
        "HS* JWT algorithms require a config.auth.secret_key of at least 32 bytes.",
    ),
    "access_token_audience_empty": (
        "auth mount audiences are non-empty",
        "Every auth mount must have a non-empty effective access token audience.",
    ),
    "cookie_httponly_disabled_in_production": (
        "auth.cookie_httponly is True for cookie authentication",
        "Production cookie authentication requires HttpOnly cookies.",
    ),
}


def _validation_exec_env(ctx: SecurityCheckContext) -> str | None:
    """Return the exec_env the auth validators should see for ``ctx``.

    ``ctx.is_prod`` is the single production decision for the auth checks,
    but the validators branch on the exec_env string. When the two fields
    disagree, the context is mapped to the canonical exec_env for
    ``ctx.is_prod`` so the validators cannot answer a different question.
    """
    if AuthConfig.is_production_env(ctx.exec_env) == ctx.is_prod:
        return ctx.exec_env
    return "prod" if ctx.is_prod else "dev"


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
    if not fast_domain_config.auth.enable:
        return [pass_result("auth production safety", "skipped: auth.enable is False")]
    if not extra_is_available("auth"):
        return [pass_result("auth production safety", "skipped: auth extra is unavailable")]

    error = _production_safety_error(_validation_exec_env(ctx))
    if error:
        return [fail_result("auth production safety", error)]
    return [pass_result("auth production safety")]


def check_auth_flags(ctx: SecurityCheckContext) -> list[SecurityCheckResult]:
    if not ctx.is_prod:
        return []

    auth = fast_domain_config.auth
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

    if not extra_is_available("auth"):
        results.append(pass_result(AUTH_FLAGS_LABEL, "skipped: auth extra is unavailable"))
        return results

    exec_env = _validation_exec_env(ctx)
    safety_auth = auth if auth.enable else replace(auth, enable=True)
    codes = {
        issue.code
        for issue in collect_auth_config_issues(safety_auth, exec_env=exec_env)
        if issue.code is not None
    }
    is_production_env = auth.is_production_env(exec_env)

    if "cookie_secure_in_production" not in codes:
        results.append(pass_result("auth.cookie_secure is True"))
    else:
        results.append(fail_result("auth.cookie_secure is True"))

    for code, (label, detail) in AUTH_VALIDATION_FAILURES.items():
        if code in codes:
            results.append(fail_result(label, detail))

    if not auth.allow_user_registration:
        results.append(pass_result("allow_user_registration is False"))
    elif "allow_user_registration_in_production" in codes:
        results.append(
            fail_result(
                "allow_user_registration is enabled without production opt-in",
                "Public registration in production requires "
                "config.auth.allow_user_registration_in_production=True.",
            )
        )
    else:
        label = (
            "allow_user_registration is enabled with production opt-in"
            if is_production_env
            else "allow_user_registration is enabled"
        )
        results.append(pass_result(label))

    registration_mounts = [
        ("default" if index == 0 else mount.tenant)
        for index, mount in enumerate(auth.resolve_all_mounts())
        if mount.allow_user_registration
    ]
    if not registration_mounts:
        results.append(
            pass_result(REGISTRATION_RATE_LIMIT_LABEL, "no public registration enabled")
        )
    elif auth.registration_rate_limit_enabled:
        results.append(
            pass_result(
                REGISTRATION_RATE_LIMIT_LABEL,
                f"enabled for mounts: {', '.join(registration_mounts)}",
            )
        )
    else:
        results.append(
            fail_result(
                REGISTRATION_RATE_LIMIT_LABEL,
                "Public registration is enabled for mounts: "
                f"{', '.join(registration_mounts)}; set "
                "config.auth.registration_rate_limit_enabled=True.",
            )
        )

    google_profiles = auth.resolve_google_signup_profiles()
    if not google_profiles:
        results.append(pass_result("google signup profiles", "no Google signup profiles configured"))
    for profile in google_profiles:
        profile_role = profile.effective_signup_role(auth)
        if profile.allow_signup:
            results.append(
                warn_result(
                    f"Google signup is enabled for {profile.path}",
                    f"Effective Google signup role: {normalize_role(profile_role)}.",
                )
            )
        else:
            results.append(pass_result(f"Google signup is disabled for {profile.path}"))

        if profile.allow_signup_in_production:
            results.append(
                warn_result(f"Google signup production opt-in is enabled for {profile.path}")
            )
        else:
            results.append(
                pass_result(f"Google signup production opt-in is disabled for {profile.path}")
            )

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
    if not auth.enable:
        return [pass_result(AUTH_TENANT_MOUNTS_LABEL, "skipped: auth.enable is False")]
    if not extra_is_available("auth"):
        return [pass_result(AUTH_TENANT_MOUNTS_LABEL, "skipped: auth extra is unavailable")]
    if not auth.tenant_mounts:
        return [pass_result(AUTH_TENANT_MOUNTS_LABEL, "no tenant_mounts configured")]

    issues = collect_auth_config_issues(auth, exec_env=_validation_exec_env(ctx))
    tenant_issues = [issue for issue in issues if issue.category in {"tenant", "tenant_mounts"}]

    if not tenant_issues:
        return [pass_result(AUTH_TENANT_MOUNTS_LABEL)]
    error = "; ".join(issue.message for issue in tenant_issues)
    if ctx.is_prod:
        return [fail_result(AUTH_TENANT_MOUNTS_LABEL, error)]
    return [warn_result(AUTH_TENANT_MOUNTS_LABEL, error)]


_IS_POSIX = os.name == "posix"


def _posix_mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def _check_token_secret_file_permissions(secret_path: Path) -> list[SecurityCheckResult]:
    """Report bad permissions on a persisted `token-secret.key`, if present.

    The file is optional (`config.auth.secret_key` may come from an
    environment variable instead), and it backs the CSRF signing secret
    (and, under HS*, the JWT signing secret) regardless of `auth.algorithm`,
    so this runs independently of the RS*-only checks below.
    """
    if not _IS_POSIX:
        return []
    if not secret_path.exists():
        return []

    mode = _posix_mode(secret_path)
    if mode & (stat.S_IRWXG | stat.S_IRWXO):
        return [
            fail_result(
                AUTH_KEY_FILES_LABEL,
                f"{secret_path.name} must not be readable or writable by "
                f"group or other (mode {oct(mode)})",
            )
        ]
    return []


def check_auth_key_files(ctx: SecurityCheckContext) -> list[SecurityCheckResult]:
    auth = fast_domain_config.auth

    if not auth.enable:
        return [pass_result(AUTH_KEY_FILES_LABEL, "skipped: auth.enable is False")]
    if not extra_is_available("auth"):
        return [pass_result(AUTH_KEY_FILES_LABEL, "skipped: auth extra is unavailable")]

    from fast_domain.auth.jwt import is_asymmetric_jwt_algorithm
    from fast_domain.auth.ops import (
        default_auth_key_dir,
        default_auth_key_id,
        default_key_paths,
    )

    algorithm = (auth.algorithm or "").upper()
    try:
        token_secret_path = default_auth_key_dir(fast_domain_config) / "token-secret.key"
    except ValueError:
        results = []
    else:
        results = _check_token_secret_file_permissions(token_secret_path)

    if not is_asymmetric_jwt_algorithm(algorithm):
        results.append(
            pass_result(AUTH_KEY_FILES_LABEL, "RS* key file checks skipped: algorithm is not RS*")
        )
        return results

    try:
        key_id = auth.key_id or default_auth_key_id(fast_domain_config)
        private_key_path, public_key_path = default_key_paths(
            fast_domain_config.data_path, key_id
        )
    except ValueError as exc:
        results.append(fail_result(AUTH_KEY_FILES_LABEL, str(exc)))
        return results

    missing = [path.name for path in (private_key_path, public_key_path) if not path.exists()]
    if missing:
        if auth.private_key and auth.public_key:
            results.append(
                warn_result(
                    AUTH_KEY_FILES_LABEL,
                    "key material is set inline on config.auth, not loaded from "
                    f"{', '.join(missing)}; file permission checks skipped",
                )
            )
            return results
        missing_detail = f"missing key file(s): {', '.join(missing)}"
        if ctx.is_prod:
            results.append(fail_result(AUTH_KEY_FILES_LABEL, missing_detail))
            return results
        results.append(
            warn_result(
                AUTH_KEY_FILES_LABEL,
                f"{missing_detail}; run auth.generate-rs256-keypair "
                "(FAIL in production)",
            )
        )
        return results

    if "PRIVATE KEY-----" not in private_key_path.read_text(encoding="utf-8"):
        results.append(
            fail_result(
                AUTH_KEY_FILES_LABEL,
                f"{private_key_path.name} does not look like a PEM private key",
            )
        )
        return results
    if "PUBLIC KEY-----" not in public_key_path.read_text(encoding="utf-8"):
        results.append(
            fail_result(
                AUTH_KEY_FILES_LABEL,
                f"{public_key_path.name} does not look like a PEM public key",
            )
        )
        return results

    if not _IS_POSIX:
        results.append(
            pass_result(
                AUTH_KEY_FILES_LABEL,
                "file permission checks are skipped on non-POSIX platforms",
            )
        )
        return results

    private_mode = _posix_mode(private_key_path)
    if private_mode & (stat.S_IRWXG | stat.S_IRWXO):
        results.append(
            fail_result(
                AUTH_KEY_FILES_LABEL,
                f"{private_key_path.name} must not be readable or writable by "
                f"group or other (mode {oct(private_mode)})",
            )
        )
        return results

    public_mode = _posix_mode(public_key_path)
    if public_mode & (stat.S_IWGRP | stat.S_IWOTH):
        results.append(
            fail_result(
                AUTH_KEY_FILES_LABEL,
                f"{public_key_path.name} must not be writable by group or "
                f"other (mode {oct(public_mode)})",
            )
        )
        return results

    results.append(pass_result(AUTH_KEY_FILES_LABEL))
    return results
