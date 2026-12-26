"""Auth mount configuration: tenant mounts and mount resolution.

Defines the config-time mount types (``GoogleSignupProfile``, ``TenantMount``,
``ResolvedAuthMount``) and the module functions that resolve them from an
``AuthConfig``. ``AuthConfig``'s ``resolve_*`` / ``find_tenant_mount`` methods
are thin delegations to the functions here.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Protocol, TypeVar

from fast_domain.auth.normalization import normalize_tenant

if TYPE_CHECKING:
    from fast_domain.auth.config import AuthConfig

DEFAULT_SELF_DELETION_MAX_TOKEN_AGE_SECONDS = 600


@dataclass
class GoogleSignupProfile:
    """Configuration for one exact-path Google ID token sign-in mount."""

    path: str = ""
    allow_signup: bool = False
    signup_role: str | None = None
    client_id: str | None = None
    client_secret: str | None = None
    allowed_redirect_uris: list[str] | None = None
    allow_signup_in_production: bool = False
    tenant: str | None = None
    require_pkce: bool | None = None
    require_nonce: bool | None = None

    def effective_client_id(self, auth: "AuthConfig") -> str | None:
        return self.client_id if self.client_id is not None else auth.google_client_id

    def effective_client_secret(self, auth: "AuthConfig") -> str | None:
        return (
            self.client_secret
            if self.client_secret is not None
            else auth.google_client_secret
        )

    def effective_allowed_redirect_uris(self, auth: "AuthConfig") -> list[str]:
        return (
            self.allowed_redirect_uris
            if self.allowed_redirect_uris is not None
            else auth.google_allowed_redirect_uris
        )

    def effective_signup_role(self, auth: "AuthConfig") -> str:
        return self.signup_role if self.signup_role is not None else auth.default_user_role

    def effective_tenant(self, auth: "AuthConfig") -> str:
        return self.tenant if self.tenant is not None else auth.tenant

    def effective_require_pkce(self, auth: "AuthConfig") -> bool:
        return self.require_pkce if self.require_pkce is not None else auth.google_require_pkce

    def effective_require_nonce(self, auth: "AuthConfig") -> bool:
        return self.require_nonce if self.require_nonce is not None else auth.google_require_nonce


@dataclass
class TenantMount:
    """Configuration for one tenant-scoped auth mount.

    The default auth mount is described by the top-level ``AuthConfig`` fields
    (``base_path``, ``access_token_audience``, ``cookie_name``, etc.) and named
    by ``AuthConfig.tenant``. Each ``TenantMount`` describes an additional
    mount, at its own ``base_path``, for another tenant.
    """

    tenant: str
    base_path: str
    audience: str | list[str] | None = None
    cookie_name: str | None = None
    csrf_cookie_name: str | None = None
    login_device_cookie_name: str | None = None
    default_user_role: str | None = None
    allow_user_registration: bool = False
    allow_user_registration_in_production: bool = False
    allow_self_deletion: bool = False
    self_deletion_max_token_age_seconds: int | None = None
    allow_password_login: bool = True
    google: GoogleSignupProfile | None = None

    def effective_audience(self) -> str | list[str]:
        return self.audience if self.audience is not None else f"fast-domain:{self.tenant}"

    def effective_cookie_name(self) -> str:
        return self.cookie_name if self.cookie_name is not None else f"{self.tenant}_access_token"

    def effective_csrf_cookie_name(self) -> str:
        return (
            self.csrf_cookie_name
            if self.csrf_cookie_name is not None
            else f"{self.tenant}_csrf_token"
        )

    def effective_login_device_cookie_name(self) -> str:
        return (
            self.login_device_cookie_name
            if self.login_device_cookie_name is not None
            else f"{self.tenant}_login_device_cookie"
        )

    def effective_default_user_role(self, auth: "AuthConfig") -> str:
        return (
            self.default_user_role
            if self.default_user_role is not None
            else auth.default_user_role
        )

    def effective_self_deletion_max_token_age_seconds(self, auth: "AuthConfig") -> int:
        return (
            self.self_deletion_max_token_age_seconds
            if self.self_deletion_max_token_age_seconds is not None
            else auth.self_deletion_max_token_age_seconds
        )


@dataclass(frozen=True)
class ResolvedAuthMount:
    """Effective settings for one auth mount (the default tenant or a TenantMount)."""

    tenant: str
    base_path: str
    audience: str | list[str]
    cookie_name: str
    csrf_cookie_name: str
    login_device_cookie_name: str
    allow_user_registration: bool
    allow_user_registration_in_production: bool
    default_user_role: str
    allow_self_deletion: bool
    allow_password_login: bool = True
    self_deletion_max_token_age_seconds: int = DEFAULT_SELF_DELETION_MAX_TOKEN_AGE_SECONDS

    @property
    def login_endpoint(self) -> str:
        return f"{self.base_path}/login"

    @property
    def logout_endpoint(self) -> str:
        return f"{self.base_path}/logout"

    @property
    def logout_all_endpoint(self) -> str:
        return f"{self.base_path}/logout-all"

    @property
    def me_endpoint(self) -> str:
        return f"{self.base_path}/me"

    @property
    def token_url(self) -> str:
        """BearerTransport用の相対パス（先頭の / を除く）"""
        return f"{self.base_path.lstrip('/')}/login"


def _audience_set(audience: str | list[str]) -> frozenset[str]:
    return frozenset([audience] if isinstance(audience, str) else audience)


def _base_path_overlaps(a: str, b: str) -> bool:
    """Return True when ``a`` and ``b`` are equal or one is a path-segment prefix of the other."""
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    if not longer.startswith(shorter):
        return False
    return len(longer) == len(shorter) or longer[len(shorter)] == "/"


class _HasBasePath(Protocol):
    @property
    def base_path(self) -> str: ...


_MountT = TypeVar("_MountT", bound=_HasBasePath)


def _longest_prefix_mount(mounts: Iterable[_MountT], path: str) -> _MountT | None:
    """Return the mount whose ``base_path`` is the longest path-segment prefix of ``path``.

    ``resolve_mount_for_path`` (mounts resolved from an ``AuthConfig``) and
    ``backend.find_auth_mount_for_path`` (the runtime mount registry) share this
    rule, which decides which tenant's auth applies to a path. Of several
    matching mounts with a ``base_path`` of the same length, the first wins.
    """
    best: _MountT | None = None
    for mount in mounts:
        if path == mount.base_path or path.startswith(f"{mount.base_path}/"):
            if best is None or len(mount.base_path) > len(best.base_path):
                best = mount
    return best


def resolve_default_mount(auth: "AuthConfig") -> ResolvedAuthMount:
    """Return the effective settings for the default tenant mount."""
    return ResolvedAuthMount(
        tenant=normalize_tenant(auth.tenant),
        base_path=auth.base_path,
        audience=auth.access_token_audience,
        cookie_name=auth.cookie_name,
        csrf_cookie_name=auth.csrf_cookie_name,
        login_device_cookie_name=auth.login_device_cookie_name,
        allow_user_registration=auth.allow_user_registration,
        allow_user_registration_in_production=auth.allow_user_registration_in_production,
        default_user_role=auth.default_user_role,
        allow_self_deletion=auth.allow_self_deletion,
        allow_password_login=auth.allow_password_login,
        self_deletion_max_token_age_seconds=auth.self_deletion_max_token_age_seconds,
    )


def resolve_tenant_mount(auth: "AuthConfig", mount: TenantMount) -> ResolvedAuthMount:
    """Return the effective settings for one configured ``TenantMount``."""
    return ResolvedAuthMount(
        tenant=normalize_tenant(mount.tenant),
        base_path=mount.base_path,
        audience=mount.effective_audience(),
        cookie_name=mount.effective_cookie_name(),
        csrf_cookie_name=mount.effective_csrf_cookie_name(),
        login_device_cookie_name=mount.effective_login_device_cookie_name(),
        allow_user_registration=mount.allow_user_registration,
        allow_user_registration_in_production=mount.allow_user_registration_in_production,
        default_user_role=mount.effective_default_user_role(auth),
        allow_self_deletion=mount.allow_self_deletion,
        allow_password_login=mount.allow_password_login,
        self_deletion_max_token_age_seconds=(
            mount.effective_self_deletion_max_token_age_seconds(auth)
        ),
    )


def resolve_all_mounts(auth: "AuthConfig") -> list[ResolvedAuthMount]:
    """Return the default mount followed by every configured tenant mount."""
    return [resolve_default_mount(auth)] + [
        resolve_tenant_mount(auth, mount) for mount in auth.tenant_mounts
    ]


def resolve_google_signup_profiles(auth: "AuthConfig") -> list[GoogleSignupProfile]:
    """Return global Google profiles plus profiles declared on tenant mounts."""
    profiles = list(auth.google_signup_profiles)
    for mount in auth.tenant_mounts:
        if mount.google is None:
            continue
        profiles.append(
            replace(
                mount.google,
                path=mount.google.path or f"{mount.base_path.rstrip('/')}/google",
                tenant=(
                    mount.google.tenant
                    if mount.google.tenant is not None
                    else mount.tenant
                ),
                signup_role=(
                    mount.google.signup_role
                    if mount.google.signup_role is not None
                    else mount.effective_default_user_role(auth)
                ),
            )
        )
    return profiles


def find_tenant_mount(auth: "AuthConfig", tenant: str) -> TenantMount | None:
    """Return the configured ``TenantMount`` named ``tenant``, if any."""
    normalized = normalize_tenant(tenant)
    for mount in auth.tenant_mounts:
        if normalize_tenant(mount.tenant) == normalized:
            return mount
    return None


def resolve_mount_for_path(auth: "AuthConfig", path: str) -> ResolvedAuthMount | None:
    """Return the mount whose base_path is a path-segment prefix of ``path``, if any."""
    return _longest_prefix_mount(resolve_all_mounts(auth), path)


def resolve_mount(auth: "AuthConfig", tenant: str | None = None) -> ResolvedAuthMount:
    """Return the effective mount settings for ``tenant`` (default: the default tenant)."""
    if tenant is None:
        return resolve_default_mount(auth)
    normalized = normalize_tenant(tenant)
    if normalized == normalize_tenant(auth.tenant):
        return resolve_default_mount(auth)
    mount = find_tenant_mount(auth, normalized)
    if mount is None:
        raise ValueError(f"Unknown auth tenant mount: {tenant!r}")
    return resolve_tenant_mount(auth, mount)


__all__ = [
    "DEFAULT_SELF_DELETION_MAX_TOKEN_AGE_SECONDS",
    "GoogleSignupProfile",
    "ResolvedAuthMount",
    "TenantMount",
    "find_tenant_mount",
    "resolve_all_mounts",
    "resolve_default_mount",
    "resolve_google_signup_profiles",
    "resolve_mount",
    "resolve_mount_for_path",
    "resolve_tenant_mount",
]
