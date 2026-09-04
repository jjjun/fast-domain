"""Authentication route aggregation."""

from __future__ import annotations

from fastapi import APIRouter

from fast_domain.auth._config import load_auth_config_or_default
from fast_domain.auth.backend import AuthMount, configure_auth, get_auth_mount
from fast_domain.auth.jwt import is_asymmetric_jwt_algorithm

from .admin import create_admin_router
from .csrf import create_csrf_router
from .google import create_google_router
from .jwks import create_jwks_router
from .login import create_login_router
from .profile import create_profile_router
from .register import create_register_router


def _build_mount_router(mount: AuthMount) -> APIRouter:
    """Build login/logout, CSRF, profile, and (when allowed) register routes."""
    mount_router = APIRouter(prefix=mount.base_path, tags=["Authentication"])
    mount_router.include_router(create_login_router(mount))
    mount_router.include_router(create_csrf_router(mount))
    if mount.allow_user_registration:
        mount_router.include_router(create_register_router(mount))
    mount_router.include_router(create_profile_router(mount.current_active_user))
    return mount_router


def create_auth_router() -> APIRouter:
    """Create the authentication router."""
    configure_auth()

    auth_config = load_auth_config_or_default().auth
    root_router = APIRouter()

    default_mount = get_auth_mount()
    auth_router = _build_mount_router(default_mount)
    if auth_config.google_enable:
        auth_router.include_router(
            create_google_router(
                default_mount,
                path="/google/id-token",
                allow_signup=auth_config.google_allow_signup,
                signup_role=(
                    auth_config.google_signup_role
                    if auth_config.google_signup_role is not None
                    else auth_config.default_user_role
                ),
                client_id=auth_config.google_client_id,
                client_secret=auth_config.google_client_secret,
                allowed_redirect_uris=auth_config.google_allowed_redirect_uris,
            )
        )
    auth_router.include_router(create_admin_router())
    root_router.include_router(auth_router)

    for tenant_mount in auth_config.tenant_mounts:
        root_router.include_router(_build_mount_router(get_auth_mount(tenant_mount.tenant)))

    for profile in auth_config.google_signup_profiles:
        profile_mount = get_auth_mount(profile.effective_tenant(auth_config))
        root_router.include_router(
            create_google_router(
                profile_mount,
                path=profile.path,
                allow_signup=profile.allow_signup,
                signup_role=profile.effective_signup_role(auth_config),
                client_id=profile.effective_client_id(auth_config),
                sign_in_roles=profile.sign_in_roles,
                client_secret=profile.effective_client_secret(auth_config),
                allowed_redirect_uris=profile.effective_allowed_redirect_uris(auth_config),
            ),
            tags=["Authentication"],
        )
    root_router.include_router(
        create_jwks_router(
            enabled=auth_config.jwks_enabled,
            path=auth_config.jwks_path,
            cache_control=auth_config.jwks_cache_control,
            algorithm=auth_config.algorithm,
            public_key=auth_config.public_key,
            key_id=auth_config.key_id,
            algorithm_is_asymmetric=is_asymmetric_jwt_algorithm,
        )
    )
    return root_router


__all__ = ["create_auth_router"]
