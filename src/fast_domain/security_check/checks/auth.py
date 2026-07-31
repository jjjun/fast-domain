from dataclasses import replace

from fast_domain.auth.config import AuthConfig, AuthProductionConfigError
from fast_domain.auth.normalization import normalize_role
from fast_domain.config import config as fast_domain_config
from fast_domain.security_check.context import (
    SecurityCheckContext,
    SecurityCheckResult,
    fail_result,
    pass_result,
    warn_result,
)

AUTH_ENABLED_LABEL = "auth is enabled in production"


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
        profile_role = (
            profile.signup_role
            if profile.signup_role is not None
            else auth.default_user_role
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
