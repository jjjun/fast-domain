"""Authentication dependencies.

認証・認可に関する依存関数を提供。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from repom.database import get_async_db_session
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.auth.backend import (
    current_active_user,
    current_user_optional,
    get_current_active_user_for,
    get_current_optional_user_for,
)
from fast_domain.auth.capabilities import get_capability, normalize_capability_name
from fast_domain.auth.models import User, UserRole
from fast_domain.auth.normalization import normalize_role, normalize_tenant

# Re-export common dependencies
get_current_active_user = current_active_user


def get_current_user_with_role(required_role: str | UserRole):
    """指定されたロールを持つユーザを要求する依存関数ファクトリ

    Args:
        required_role: 必要なロール

    Returns:
        依存関数
    """

    async def _get_user(
        user: User = Depends(get_current_active_user),
    ) -> User:
        if not user.has_role(required_role):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient permissions. Required role: {required_role}",
            )
        return user

    return _get_user


def _role_allowlist(
    roles: tuple[str | UserRole, ...],
    include_admin: bool,
) -> list[str]:
    """Return the normalized, de-duplicated roles a role gate allows, in order."""
    allowed_roles = list(dict.fromkeys(normalize_role(role) for role in roles))
    admin_role = normalize_role(UserRole.ADMIN)
    if include_admin and admin_role not in allowed_roles:
        allowed_roles.append(admin_role)
    if not allowed_roles:
        raise ValueError("At least one role is required")
    return allowed_roles


def _role_gate(user_dependency: Callable, allowed_roles: list[str]):
    """Build a dependency requiring ``user_dependency``'s user to hold an allowed role.

    ``require_any_role`` and ``require_tenant_role`` share this gate; they
    differ only in the dependency that resolves the user.
    """
    allowed_role_set = set(allowed_roles)

    async def _get_user(user: User = Depends(user_dependency)) -> User:
        if normalize_role(user.role) not in allowed_role_set:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "Insufficient permissions. Required roles: "
                    f"{', '.join(allowed_roles)}"
                ),
            )
        return user

    return _get_user


def require_any_role(
    *roles: str | UserRole,
    include_admin: bool = True,
):
    """Require an active user whose role is in an explicit allowlist."""
    allowed_roles = _role_allowlist(roles, include_admin)
    return _role_gate(get_current_active_user, allowed_roles)


def require_tenant(tenant: str):
    """Require an active user authenticated through ``tenant``'s auth mount.

    Resolving the user through that tenant's ``current_active_user`` dependency
    already requires the presented token's audience to match the tenant. The
    tenant equality check below is intentionally redundant with that audience
    check, so a misconfigured shared audience still fails closed.
    """
    normalized_tenant = normalize_tenant(tenant)
    tenant_dependency = get_current_active_user_for(normalized_tenant)

    async def _get_user(user: User = Depends(tenant_dependency)) -> User:
        if not is_tenant_member(user, normalized_tenant):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="TENANT_MISMATCH",
            )
        return user

    return _get_user


def is_tenant_member(user: User, tenant: str) -> bool:
    """Return whether ``user`` belongs to ``tenant`` after normalization."""
    return normalize_tenant(user.tenant) == normalize_tenant(tenant)


def require_feature_enabled(is_enabled: Callable[[], bool]):
    """Require a feature flag to be enabled, hiding disabled features with 404."""

    async def _check_feature_enabled() -> None:
        if not is_enabled():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Not Found",
            )

    return _check_feature_enabled


def require_capability(tenant: str, name: str):
    """Require a tenant user to have a true per-user capability."""
    normalized_tenant = normalize_tenant(tenant)
    capability_name = normalize_capability_name(name)
    tenant_dependency = require_tenant(normalized_tenant)

    async def _get_user(
        request: Request,
        user: User = Depends(tenant_dependency),
        session: AsyncSession = Depends(get_async_db_session),
    ) -> User:
        cache = request.scope.setdefault("state", {}).setdefault(
            "_fast_domain_auth_capability_cache", {}
        )
        cache_key = (user.id, capability_name)
        if cache_key not in cache:
            cache[cache_key] = await get_capability(session, user.id, capability_name)
        if not cache[cache_key]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="CAPABILITY_REQUIRED",
            )
        return user

    return _get_user


def require_tenant_role(
    tenant: str,
    *roles: str | UserRole,
    include_admin: bool = False,
):
    """Require ``tenant``'s current active user to hold one of an allowlist of roles.

    Composes ``require_tenant(tenant)`` with the allowlist semantics of
    ``require_any_role``. Unlike ``require_any_role``, ``include_admin``
    defaults to False here because tenant surfaces have no admins.
    """
    # The roles are checked before the tenant: an invalid allowlist raises
    # without registering the tenant's stable user dependency.
    allowed_roles = _role_allowlist(roles, include_admin)
    return _role_gate(require_tenant(tenant), allowed_roles)


# require_admin shares get_current_user_with_role's threshold check for UserRole.ADMIN.
require_admin = get_current_user_with_role(UserRole.ADMIN)


async def get_optional_user(
    user: Optional[User] = Depends(current_user_optional),
) -> Optional[User]:
    """認証トークンがあればユーザーを取得、なければ None を返す

    未ログイン状態でもエラーを出さずに API を呼び出せるようにする。
    認証は任意（Optional）で、トークンがない場合や無効な場合は None を返す。

    FastAPI Users の optional=True 機能を使用しているため、
    トークンエラー時に HTTPException を投げずに None を返す。

    Args:
        user: FastAPI Users が取得したユーザー（None の場合あり）

    Returns:
        ログイン中のユーザー、または None

    Examples:
        >>> from fast_domain.auth.dependencies import get_optional_user
        >>>
        >>> @router.get("/items")
        >>> def list_items(current_user: Optional[User] = Depends(get_optional_user)):
        >>>     if current_user:
        >>>         # ログイン済み：パーソナライズされた結果
        >>>         return get_items_for_user(current_user.id)
        >>>     else:
        >>>         # 未ログイン：デフォルトの結果
        >>>         return get_public_items()

    Note:
        - get_current_active_user との違い：
          - get_current_active_user: 認証必須、エラー時に 401
          - get_optional_user: 認証任意、未認証・無効 token・inactive user は None
    """
    return user


async def get_optional_user_any_mount(
    request: Request,
    session: AsyncSession = Depends(get_async_db_session),
) -> User | None:
    """Return the first active user accepted by any current auth mount.

    The mount registry is read at request time, so this dependency stays valid
    across a later ``configure_auth()`` rebuild.
    """
    from fast_domain.auth.backend import get_jwt_strategy, iter_auth_mounts
    from fast_domain.auth.manager import TenantScopedUserDatabase, build_user_manager
    from fast_domain.auth.streaming import extract_stream_auth_tokens

    for mount in iter_auth_mounts():
        tokens = extract_stream_auth_tokens(request, mount.settings)
        if not tokens:
            continue

        strategy = get_jwt_strategy(mount.tenant)
        user_db = TenantScopedUserDatabase(session, User, mount.tenant)
        user_manager = build_user_manager(user_db)
        for token in tokens:
            user = await strategy.read_token(token, user_manager)
            if user is not None and user.is_active:
                return user

    return None


def get_optional_user_for(tenant: str):
    """Return a dependency resolving ``tenant``'s current active user, or None.

    Tenant-scoped counterpart to ``get_optional_user``, composed from
    ``backend.get_current_optional_user_for(tenant)`` the same way
    ``require_tenant(tenant)`` composes ``get_current_active_user_for(tenant)``.
    """
    tenant_dependency = get_current_optional_user_for(tenant)

    async def _get_user(
        user: Optional[User] = Depends(tenant_dependency),
    ) -> Optional[User]:
        return user

    return _get_user
