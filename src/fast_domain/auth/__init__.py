"""Authentication and authorization package for fast-domain.

Import runtime objects from their concrete modules to avoid circular imports.

Common imports:

    from fast_domain.auth.config import AuthConfig
    from fast_domain.auth.models import User, UserRole
    from fast_domain.auth.schemas import (
        AdminUserCreate,
        AdminUserUpdate,
        ManagedUserRead,
        ProfileUpdateRequest,
        PublicUserCreate,
    )
    from fast_domain.auth.dependencies import (
        get_current_active_user,
        get_current_user_with_role,
        get_optional_user,
        require_admin,
    )

Example:

    def hook_config(config):
        config.auth.enable = True
        config.auth.secret_key = os.getenv("SECRET_KEY")
        return config

    from fastapi import Depends
    from fast_domain.auth.dependencies import require_admin
    from fast_domain.dependencies import pagination_params
    from fast_domain.endpoints import list_endpoint
    from fast_domain.repom import build_order_by_query_depends

    @list_endpoint(UserRepository)
    def list_users(
        current_user=Depends(require_admin),
        pagination: dict = Depends(pagination_params),
        order_params: dict = Depends(build_order_by_query_depends(UserRepository)),
    ):
        pass
"""

from typing import Any

__all__ = ["is_tenant_member"]


# Keep the dependency import lazy because repom loads the project config hook
# while its database module is still initializing.
def __getattr__(name: str) -> Any:
    if name == "is_tenant_member":
        from fast_domain.auth.dependencies import is_tenant_member

        return is_tenant_member
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
