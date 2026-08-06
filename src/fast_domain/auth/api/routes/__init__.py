"""Authentication route aggregation."""

from __future__ import annotations

from fastapi import APIRouter

from fast_domain.auth._config import load_auth_config_or_default
from fast_domain.auth.backend import configure_auth
from fast_domain.auth.jwt import is_asymmetric_jwt_algorithm

from .admin import create_admin_router
from .csrf import create_csrf_router
from .google import create_google_router
from .jwks import create_jwks_router
from .login import create_login_router
from .profile import create_profile_router
from .register import create_register_router


def create_auth_router() -> APIRouter:
    """Create the authentication router."""
    configure_auth()

    auth_config = load_auth_config_or_default().auth
    root_router = APIRouter()
    auth_router = APIRouter(prefix=auth_config.base_path, tags=["Authentication"])

    auth_router.include_router(create_login_router())
    auth_router.include_router(create_csrf_router())
    if auth_config.google_enable:
        auth_router.include_router(
            create_google_router(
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
    if auth_config.allow_user_registration:
        auth_router.include_router(create_register_router())
    auth_router.include_router(create_admin_router())
    auth_router.include_router(create_profile_router())

    root_router.include_router(auth_router)
    for profile in auth_config.google_signup_profiles:
        root_router.include_router(
            create_google_router(
                path=profile.path,
                allow_signup=profile.allow_signup,
                signup_role=(
                    profile.signup_role
                    if profile.signup_role is not None
                    else auth_config.default_user_role
                ),
                client_id=(
                    profile.client_id
                    if profile.client_id is not None
                    else auth_config.google_client_id
                ),
                sign_in_roles=profile.sign_in_roles,
                client_secret=(
                    profile.client_secret
                    if profile.client_secret is not None
                    else auth_config.google_client_secret
                ),
                allowed_redirect_uris=(
                    profile.allowed_redirect_uris
                    if profile.allowed_redirect_uris is not None
                    else auth_config.google_allowed_redirect_uris
                ),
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
