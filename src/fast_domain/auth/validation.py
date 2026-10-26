"""Structured auth configuration validators.

``AuthConfig.validate_production_safety`` used to be one long method that
built a flat list of free-text error messages. This module splits that body
into one function per concern, each returning a list of ``ConfigIssue``
entries so callers (like the security check package) can select issues by
category instead of grepping the joined message for a substring.

Every message below is copied verbatim from the original validator so
``AuthProductionConfigError`` keeps raising the same "; "-joined text.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from fast_domain.auth.mounts import _audience_set, _base_path_overlaps
from fast_domain.auth.normalization import normalize_tenant
from fast_domain.optional_dependencies import MissingOptionalDependencyError

if TYPE_CHECKING:
    from fast_domain.auth.config import AuthConfig


@dataclass(frozen=True)
class ConfigIssue:
    """One auth configuration problem found by a category validator."""

    category: str
    message: str
    code: str | None = None


def _collect_google_profile_issues(
    auth: "AuthConfig", *, exec_env: str | None
) -> list[ConfigIssue]:
    """Profile path validity/uniqueness, tenant membership, roles, and opt-in."""
    issues: list[ConfigIssue] = []
    profile_paths: set[str] = set()
    profiles = auth.resolve_google_signup_profiles()
    known_tenant_names: set[str] = set()
    try:
        known_tenant_names.add(normalize_tenant(auth.tenant or ""))
    except ValueError:
        pass
    for mount in auth.tenant_mounts:
        try:
            known_tenant_names.add(normalize_tenant(mount.tenant))
        except ValueError:
            pass

    for mount in auth.tenant_mounts:
        profile = mount.google
        if profile is None or profile.tenant is None:
            continue
        try:
            mount_tenant = normalize_tenant(mount.tenant)
            profile_tenant = normalize_tenant(profile.tenant)
        except ValueError:
            continue
        if profile_tenant != mount_tenant:
            issues.append(
                ConfigIssue(
                    "google_profiles",
                    "TenantMount.google tenant must match its mount tenant: "
                    f"{profile.path or mount.base_path + '/google'} "
                    f"(tenant={profile.tenant!r}, mount tenant={mount.tenant!r})",
                )
            )

    for profile in profiles:
        if not profile.path or not profile.path.startswith("/"):
            issues.append(
                ConfigIssue(
                    "google_profiles",
                    "config.auth.google_signup_profiles paths must be non-empty "
                    "absolute paths",
                )
            )
        elif profile.path in profile_paths:
            issues.append(
                ConfigIssue(
                    "google_profiles",
                    "config.auth.google_signup_profiles paths must be unique: "
                    f"{profile.path}",
                )
            )
        else:
            profile_paths.add(profile.path)
        if profile.tenant is not None:
            try:
                profile_tenant_name = normalize_tenant(profile.tenant)
            except ValueError:
                issues.append(
                    ConfigIssue(
                        "google_profiles",
                        "config.auth.google_signup_profiles tenant must not be "
                        f"blank: {profile.path}",
                    )
                )
            else:
                if profile_tenant_name not in known_tenant_names:
                    issues.append(
                        ConfigIssue(
                            "google_profiles",
                            "config.auth.google_signup_profiles tenant must be "
                            "the default tenant or a tenant_mounts entry: "
                            f"{profile.path} (tenant={profile.tenant!r})",
                        )
                    )
        if not auth.enable:
            issues.append(
                ConfigIssue(
                    "google_profiles",
                    "config.auth.enable must be True when Google signup profiles "
                    "are configured",
                )
            )
        effective_client_id = profile.effective_client_id(auth)
        effective_client_secret = profile.effective_client_secret(auth)
        effective_redirect_uris = profile.effective_allowed_redirect_uris(auth)
        if not effective_client_id or not effective_client_id.strip():
            issues.append(
                ConfigIssue(
                    "google_profiles",
                    "Each Google signup profile requires a usable effective client_id",
                )
            )
        if effective_client_secret and auth.is_production_env(exec_env):
            if not effective_redirect_uris:
                issues.append(
                    ConfigIssue(
                        "google_profiles",
                        "Each Google code sign-in mount requires allowed_redirect_uris in production",
                    )
                )
        if profile.allow_signup:
            from fast_domain.auth.manager import requires_admin_password_guard

            signup_role = profile.effective_signup_role(auth)
            if requires_admin_password_guard(signup_role, auth.default_admin_role):
                issues.append(
                    ConfigIssue(
                        "google_profiles",
                        "The effective Google signup profile role must not be "
                        "admin-equivalent",
                    )
                )
        if auth.enable and auth.is_production_env(exec_env):
            if profile.allow_signup and not profile.allow_signup_in_production:
                issues.append(
                    ConfigIssue(
                        "google_profiles",
                        "Google signup profile "
                        f"{profile.path} requires allow_signup_in_production=True "
                        "in production",
                    )
                )
    return issues


def _collect_google_issues(auth: "AuthConfig", *, exec_env: str | None) -> list[ConfigIssue]:
    """Google settings shared by every signup profile: https jwks_url, and an
    https token_endpoint in production when any profile has an effective
    client secret."""
    issues: list[ConfigIssue] = []
    profiles = auth.resolve_google_signup_profiles()
    has_code_mount_secret = bool(auth.google_client_secret) or any(
        profile.effective_client_secret(auth) for profile in profiles
    )
    if profiles:
        if urlparse(auth.google_jwks_url).scheme.lower() != "https":
            issues.append(ConfigIssue("google", "config.auth.google_jwks_url must use https"))
        if has_code_mount_secret and (
            auth.is_production_env(exec_env)
            and urlparse(auth.google_token_endpoint).scheme.lower() != "https"
        ):
            issues.append(ConfigIssue("google", "config.auth.google_token_endpoint must use https"))
    return issues


def _collect_tenant_issues(auth: "AuthConfig") -> list[ConfigIssue]:
    """config.auth.tenant must not be blank."""
    try:
        normalize_tenant(auth.tenant or "")
    except ValueError:
        return [ConfigIssue("tenant", "config.auth.tenant must not be blank")]
    return []


def _collect_tenant_mount_issues(auth: "AuthConfig") -> list[ConfigIssue]:
    """Unique tenant names, base_path, audiences, and effective cookie names."""
    issues: list[ConfigIssue] = []
    mount_descriptors: list[tuple[str, str, str, frozenset[str], str, str, str]] = []

    try:
        default_tenant_name = normalize_tenant(auth.tenant or "")
    except ValueError:
        default_tenant_name = None
    if default_tenant_name is not None:
        mount_descriptors.append(
            (
                "the default mount",
                default_tenant_name,
                auth.base_path,
                _audience_set(auth.access_token_audience),
                auth.cookie_name,
                auth.csrf_cookie_name,
                auth.login_device_cookie_name,
            )
        )

    for mount in auth.tenant_mounts:
        label = f"tenant_mounts[tenant={mount.tenant!r}]"
        try:
            mount_tenant_name = normalize_tenant(mount.tenant)
        except ValueError:
            issues.append(ConfigIssue("tenant_mounts", f"{label} tenant must not be blank"))
            continue
        mount_descriptors.append(
            (
                label,
                mount_tenant_name,
                mount.base_path,
                _audience_set(mount.effective_audience()),
                mount.effective_cookie_name(),
                mount.effective_csrf_cookie_name(),
                mount.effective_login_device_cookie_name(),
            )
        )

    seen_tenant_names: dict[str, str] = {}
    seen_base_paths: list[tuple[str, str]] = []
    seen_audiences: list[tuple[str, frozenset[str]]] = []
    seen_cookie_fields: dict[str, tuple[str, str]] = {}
    for (
        label,
        tenant_name,
        base_path,
        audience_set,
        cookie_name,
        csrf_cookie_name,
        login_device_cookie_name,
    ) in mount_descriptors:
        if not audience_set:
            issues.append(
                ConfigIssue(
                    "tenant_mounts",
                    f"{label} effective access token audience must not be empty",
                    code="access_token_audience_empty",
                )
            )

        if tenant_name in seen_tenant_names:
            issues.append(
                ConfigIssue(
                    "tenant_mounts",
                    "config.auth tenant names must be unique across the default "
                    f"mount and tenant_mounts: {tenant_name!r} is used by both "
                    f"{seen_tenant_names[tenant_name]} and {label}",
                )
            )
        else:
            seen_tenant_names[tenant_name] = label

        if not base_path:
            issues.append(ConfigIssue("tenant_mounts", f"{label} base_path must not be blank"))
        else:
            for other_label, other_base_path in seen_base_paths:
                if _base_path_overlaps(base_path, other_base_path):
                    issues.append(
                        ConfigIssue(
                            "tenant_mounts",
                            "config.auth base_path values must be unique and none "
                            f"a prefix of another: {label} ({base_path!r}) overlaps "
                            f"{other_label} ({other_base_path!r})",
                        )
                    )
            seen_base_paths.append((label, base_path))

        for other_label, other_audience_set in seen_audiences:
            shared = audience_set & other_audience_set
            if shared:
                issues.append(
                    ConfigIssue(
                        "tenant_mounts",
                        "config.auth effective audiences must be pairwise disjoint: "
                        f"{label} and {other_label} share {sorted(shared)}",
                    )
                )
        seen_audiences.append((label, audience_set))

        for field_name, cookie_field_value in (
            ("cookie_name", cookie_name),
            ("csrf_cookie_name", csrf_cookie_name),
            ("login_device_cookie_name", login_device_cookie_name),
        ):
            other = seen_cookie_fields.get(cookie_field_value)
            if other is not None:
                other_label, other_field_name = other
                if other_field_name == field_name:
                    issues.append(
                        ConfigIssue(
                            "tenant_mounts",
                            f"config.auth effective {field_name} values must be unique: "
                            f"{cookie_field_value!r} is used by both {other_label} "
                            f"and {label}",
                        )
                    )
                else:
                    issues.append(
                        ConfigIssue(
                            "tenant_mounts",
                            f"config.auth effective {other_field_name} and {field_name} "
                            "values must not collide, since browsers share one cookie "
                            f"namespace per host: {cookie_field_value!r} is used by "
                            f"both {other_label} {other_field_name} and {label} "
                            f"{field_name}",
                        )
                    )
            else:
                seen_cookie_fields[cookie_field_value] = (label, field_name)

    return issues


def _collect_csrf_issues(
    auth: "AuthConfig", *, exec_env: str | None
) -> list[ConfigIssue]:
    """Validate the CSRF token lifetime and production cookie protection."""
    issues: list[ConfigIssue] = []
    if auth.csrf_token_ttl_seconds <= 0:
        issues.append(
            ConfigIssue("csrf", "config.auth.csrf_token_ttl_seconds must be greater than zero")
        )
    if auth.is_production_env(exec_env) and auth.enable_cookie and not auth.csrf_enabled:
        issues.append(
            ConfigIssue(
                "csrf",
                "config.auth.csrf_enabled must be True in production when cookie auth is enabled",
                code="csrf_disabled_with_cookie_auth",
            )
        )
    return issues


def _collect_login_device_cookie_issues(auth: "AuthConfig") -> list[ConfigIssue]:
    """The login device cookie lifetime must be positive when enabled."""
    if not auth.login_device_cookie_enabled or auth.login_device_cookie_max_age_seconds > 0:
        return []
    return [
        ConfigIssue(
            "login_device_cookie",
            "config.auth.login_device_cookie_max_age_seconds must be greater than zero",
        )
    ]


def _collect_transport_issues(auth: "AuthConfig") -> list[ConfigIssue]:
    """At least one of bearer/cookie must be enabled."""
    if auth.enable_bearer or auth.enable_cookie:
        return []
    return [
        ConfigIssue(
            "transport",
            "At least one authentication transport must be enabled: "
            "config.auth.enable_bearer or config.auth.enable_cookie",
        )
    ]


def _collect_rate_limit_issues(auth: "AuthConfig") -> list[ConfigIssue]:
    """Validate the shared rate-limit store and registration window settings."""
    if not (auth.login_rate_limit_enabled or auth.registration_rate_limit_enabled):
        return []

    issues: list[ConfigIssue] = []
    store_name = (auth.rate_limit_store or "").strip().lower()
    if store_name not in {"memory", "redis"}:
        issues.append(
            ConfigIssue(
                "rate_limit",
                "config.auth.rate_limit_store must be either 'memory' or 'redis'",
                code="rate_limit_store_invalid",
            )
        )
    elif store_name == "redis":
        if not (auth.rate_limit_redis_url and auth.rate_limit_redis_url.strip()):
            issues.append(
                ConfigIssue(
                    "rate_limit",
                    "config.auth.rate_limit_redis_url must be set when "
                    "config.auth.rate_limit_store='redis'",
                    code="rate_limit_redis_url_required",
                )
            )

    if auth.registration_rate_limit_enabled:
        if auth.registration_rate_limit_limit <= 0:
            issues.append(
                ConfigIssue(
                    "rate_limit",
                    "config.auth.registration_rate_limit_limit must be greater than zero",
                    code="registration_rate_limit_limit_invalid",
                )
            )
        if auth.registration_rate_limit_window_seconds <= 0:
            issues.append(
                ConfigIssue(
                    "rate_limit",
                    "config.auth.registration_rate_limit_window_seconds must be greater than zero",
                    code="registration_rate_limit_window_invalid",
                )
            )
    return issues


def _collect_secret_and_key_issues(auth: "AuthConfig") -> list[ConfigIssue]:
    """RS* key material (``keys``) and secret_key validity (``secret``)."""
    from fast_domain.auth.config import DEFAULT_AUTH_SECRET_KEY

    issues: list[ConfigIssue] = []
    asymmetric_algorithm = auth.algorithm.upper().startswith("RS")
    secret_key_is_blank = not auth.secret_key or not auth.secret_key.strip()
    if asymmetric_algorithm:
        if not auth.private_key:
            issues.append(
                ConfigIssue("keys", "config.auth.private_key must be set for RS* JWT algorithms")
            )
        if not auth.public_key:
            issues.append(
                ConfigIssue("keys", "config.auth.public_key must be set for RS* JWT algorithms")
            )
        if auth.private_key and auth.public_key:
            issues.extend(_collect_rsa_key_pair_issues(auth.private_key, auth.public_key))
        if secret_key_is_blank or auth.secret_key == DEFAULT_AUTH_SECRET_KEY:
            issues.append(
                ConfigIssue(
                    "secret",
                    "RS* JWT signing uses config.auth.private_key/public_key, but "
                    "config.auth.secret_key is still required to sign CSRF tokens "
                    "and by the FastAPI Users manager base class; "
                    "set it to a "
                    "project-specific value (not CHANGE_THIS_SECRET_KEY)",
                    code="secret_key_required",
                )
            )
    elif secret_key_is_blank or auth.secret_key == DEFAULT_AUTH_SECRET_KEY:
        issues.append(
            ConfigIssue(
                "secret",
                "config.auth.secret_key must be set and must not use "
                "CHANGE_THIS_SECRET_KEY",
                code="secret_key_required",
            )
        )
    elif auth.algorithm.upper().startswith("HS") and len(auth.secret_key.encode("utf-8")) < 32:
        issues.append(
            ConfigIssue(
                "secret",
                "config.auth.secret_key must be at least 32 bytes for HS* JWT algorithms",
                code="secret_key_too_short",
            )
        )
    return issues


def _collect_rsa_key_pair_issues(private_key: str, public_key: str) -> list[ConfigIssue]:
    """config.auth.public_key must be an RSA public key matching private_key.

    Catches the case behind issue #381: an operator points ``public_key`` at
    the same (or a different) private key PEM, e.g. by copy-pasting the wrong
    one of two similarly named env vars. Without this, the deployment came up
    and served the private key from the JWKS endpoint instead of failing here.
    """
    try:
        from cryptography.exceptions import UnsupportedAlgorithm
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
    except ModuleNotFoundError as exc:
        raise MissingOptionalDependencyError(
            "RS* key validation requires cryptography; run pip install fast-domain[auth]."
        ) from exc

    issues: list[ConfigIssue] = []
    try:
        loaded_public_key = serialization.load_pem_public_key(public_key.encode("utf-8"))
    except (ValueError, UnsupportedAlgorithm):
        try:
            serialization.load_pem_private_key(public_key.encode("utf-8"), password=None)
        except (ValueError, TypeError, UnsupportedAlgorithm):
            pass
        else:
            issues.append(
                ConfigIssue(
                    "keys",
                    "config.auth.public_key contains private key material; "
                    "check for a config.auth.private_key/public_key mix-up and "
                    "rotate both keys if this was ever deployed",
                )
            )
            return issues
        issues.append(
            ConfigIssue(
                "keys",
                "config.auth.public_key must be a valid RSA public key in PEM "
                "format",
            )
        )
        return issues
    if not isinstance(loaded_public_key, rsa.RSAPublicKey):
        issues.append(ConfigIssue("keys", "config.auth.public_key must be an RSA public key"))
        return issues

    try:
        loaded_private_key = serialization.load_pem_private_key(
            private_key.encode("utf-8"), password=None
        )
    except (ValueError, TypeError, UnsupportedAlgorithm):
        issues.append(
            ConfigIssue(
                "keys",
                "config.auth.private_key must be a valid RSA private key in "
                "PEM format",
            )
        )
        return issues
    if not isinstance(loaded_private_key, rsa.RSAPrivateKey):
        issues.append(ConfigIssue("keys", "config.auth.private_key must be an RSA private key"))
        return issues

    if loaded_private_key.public_key().public_numbers() != loaded_public_key.public_numbers():
        issues.append(
            ConfigIssue(
                "keys",
                "config.auth.public_key does not match config.auth.private_key; "
                "if this pair was ever deployed, rotate both keys rather than "
                "just correcting the mismatch",
            )
        )
    return issues


def _collect_cookie_issues(auth: "AuthConfig", *, exec_env: str | None) -> list[ConfigIssue]:
    """Validate cookie security flags and the samesite='none' requirement."""
    issues: list[ConfigIssue] = []
    if (
        auth.enable_cookie
        and auth.cookie_samesite.strip().lower() == "none"
        and not auth.cookie_secure
    ):
        issues.append(
            ConfigIssue(
                "cookie",
                "config.auth.cookie_secure must be True when "
                "config.auth.cookie_samesite='none'",
                code="cookie_samesite_none_requires_secure",
            )
        )
    if auth.is_production_env(exec_env) and auth.enable_cookie and not auth.cookie_secure:
        issues.append(
            ConfigIssue(
                "cookie",
                "config.auth.cookie_secure must be True in production",
                code="cookie_secure_in_production",
            )
        )
    if auth.is_production_env(exec_env) and auth.enable_cookie and not auth.cookie_httponly:
        issues.append(
            ConfigIssue(
                "cookie",
                "config.auth.cookie_httponly must be True in production",
                code="cookie_httponly_disabled_in_production",
            )
        )
    return issues


def _collect_registration_issues(auth: "AuthConfig", *, exec_env: str | None) -> list[ConfigIssue]:
    """Admin-equivalent default_user_role guard (every mount, every environment,
    mirroring the Google signup role check) and allow_user_registration
    production opt-in (global and per tenant mount)."""
    from fast_domain.auth.manager import requires_admin_password_guard

    issues: list[ConfigIssue] = []
    mount_registration_settings: list[tuple[str, bool, str]] = [
        (auth.tenant, auth.allow_user_registration, auth.default_user_role)
    ]
    for mount in auth.tenant_mounts:
        mount_registration_settings.append(
            (
                mount.tenant,
                mount.allow_user_registration,
                mount.effective_default_user_role(auth),
            )
        )
    for tenant, allow_user_registration, default_user_role in mount_registration_settings:
        if allow_user_registration and requires_admin_password_guard(
            default_user_role, auth.default_admin_role
        ):
            try:
                tenant_label = normalize_tenant(tenant or "")
            except ValueError:
                tenant_label = tenant
            issues.append(
                ConfigIssue(
                    "registration",
                    "The effective default_user_role for a mount with "
                    "allow_user_registration=True must not be admin-equivalent: "
                    f"tenant={tenant_label!r}",
                )
            )

    if not auth.is_production_env(exec_env):
        return issues
    if auth.allow_user_registration and not auth.allow_user_registration_in_production:
        issues.append(
            ConfigIssue(
                "registration",
                "config.auth.allow_user_registration=True requires "
                "config.auth.allow_user_registration_in_production=True in production",
                code="allow_user_registration_in_production",
            )
        )
    for mount in auth.tenant_mounts:
        if mount.allow_user_registration and not mount.allow_user_registration_in_production:
            issues.append(
                ConfigIssue(
                    "registration",
                    f"tenant_mounts entry {mount.tenant!r} requires "
                    "allow_user_registration_in_production=True in production",
                    code="tenant_mount_allow_user_registration_in_production",
                )
            )
    return issues


def _collect_password_login_issues(auth: "AuthConfig") -> list[ConfigIssue]:
    """Reject a mount that registers password accounts it cannot log in (every environment)."""
    issues: list[ConfigIssue] = []
    mount_login_settings: list[tuple[str, bool, bool]] = [
        (auth.tenant, auth.allow_password_login, auth.allow_user_registration)
    ]
    for mount in auth.tenant_mounts:
        mount_login_settings.append(
            (mount.tenant, mount.allow_password_login, mount.allow_user_registration)
        )
    for tenant, allow_password_login, allow_user_registration in mount_login_settings:
        if allow_user_registration and not allow_password_login:
            try:
                tenant_label = normalize_tenant(tenant or "")
            except ValueError:
                tenant_label = tenant
            issues.append(
                ConfigIssue(
                    "registration",
                    "A mount with allow_password_login=False must not set "
                    "allow_user_registration=True: registered accounts could not "
                    f"log in: tenant={tenant_label!r}",
                )
            )
    return issues


def _is_positive_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _collect_self_deletion_issues(auth: "AuthConfig") -> list[ConfigIssue]:
    """Reject self-deletion settings that could never succeed (every environment).

    ``DELETE {base_path}/me`` needs an access token whose ``iat`` claim is no
    older than ``self_deletion_max_token_age_seconds``.
    """
    issues: list[ConfigIssue] = []
    if not _is_positive_int(auth.self_deletion_max_token_age_seconds):
        issues.append(
            ConfigIssue(
                "self_deletion",
                "config.auth.self_deletion_max_token_age_seconds must be a positive integer",
            )
        )
    mount_deletion_settings: list[tuple[str, bool]] = [
        (auth.tenant, auth.allow_self_deletion)
    ]
    for mount in auth.tenant_mounts:
        max_token_age = mount.self_deletion_max_token_age_seconds
        if max_token_age is not None and not _is_positive_int(max_token_age):
            issues.append(
                ConfigIssue(
                    "self_deletion",
                    "TenantMount.self_deletion_max_token_age_seconds must be a positive "
                    f"integer: tenant={_tenant_label(mount.tenant)!r}",
                )
            )
        mount_deletion_settings.append((mount.tenant, mount.allow_self_deletion))
    if not auth.access_token_include_iat:
        for tenant, allow_self_deletion in mount_deletion_settings:
            if allow_self_deletion:
                issues.append(
                    ConfigIssue(
                        "self_deletion",
                        "A mount with allow_self_deletion=True requires "
                        "access_token_include_iat=True: self-deletion needs the token "
                        f"iat claim: tenant={_tenant_label(tenant)!r}",
                    )
                )
    return issues


def _tenant_label(tenant: str) -> str:
    try:
        return normalize_tenant(tenant or "")
    except ValueError:
        return tenant


def collect_auth_config_issues(auth: "AuthConfig", *, exec_env: str | None) -> list[ConfigIssue]:
    """Return every auth configuration problem found, across all categories.

    Mirrors the short-circuiting of the original single-method validator:
    when ``auth.enable`` is False, only the Google-related categories are
    evaluated (Google ID-token sign-in can be configured independently of the
    rest of the auth stack).
    """
    issues: list[ConfigIssue] = []
    issues.extend(_collect_google_profile_issues(auth, exec_env=exec_env))
    issues.extend(_collect_google_issues(auth, exec_env=exec_env))

    if not auth.enable:
        return issues

    issues.extend(_collect_tenant_issues(auth))
    issues.extend(_collect_tenant_mount_issues(auth))
    issues.extend(_collect_csrf_issues(auth, exec_env=exec_env))
    issues.extend(_collect_login_device_cookie_issues(auth))
    issues.extend(_collect_transport_issues(auth))
    issues.extend(_collect_rate_limit_issues(auth))
    issues.extend(_collect_secret_and_key_issues(auth))
    issues.extend(_collect_cookie_issues(auth, exec_env=exec_env))
    issues.extend(_collect_registration_issues(auth, exec_env=exec_env))
    issues.extend(_collect_password_login_issues(auth))
    issues.extend(_collect_self_deletion_issues(auth))
    return issues
