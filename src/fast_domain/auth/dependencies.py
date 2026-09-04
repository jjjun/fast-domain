"""Authentication dependencies.

認証・認可に関する依存関数を提供。
"""

from __future__ import annotations

from typing import Optional

from fastapi import Depends, HTTPException, status

from fast_domain.auth.backend import (
    current_active_user,
    current_user,
    current_user_optional,
    get_current_active_user_for,
)
from fast_domain.auth.models import User, UserRole
from fast_domain.auth.normalization import normalize_role, normalize_tenant

# Re-export common dependencies
get_current_user = current_user
get_current_active_user = current_active_user


def get_auth_unavailable_dependency(detail: str):
    """Return a dependency that prevents protected routes from becoming public."""

    async def _raise_auth_unavailable() -> None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Authentication is unavailable: {detail}",
        )

    return _raise_auth_unavailable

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


def require_any_role(
    *roles: str | UserRole,
    include_admin: bool = True,
):
    """Require an active user whose role is in an explicit allowlist."""
    allowed_roles = list(dict.fromkeys(normalize_role(role) for role in roles))
    admin_role = normalize_role(UserRole.ADMIN)
    if include_admin and admin_role not in allowed_roles:
        allowed_roles.append(admin_role)
    if not allowed_roles:
        raise ValueError("At least one role is required")

    allowed_role_set = set(allowed_roles)

    async def _get_user(
        user: User = Depends(get_current_active_user),
    ) -> User:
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
        if normalize_tenant(user.tenant) != normalized_tenant:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="TENANT_MISMATCH",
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
    allowed_roles = list(dict.fromkeys(normalize_role(role) for role in roles))
    admin_role = normalize_role(UserRole.ADMIN)
    if include_admin and admin_role not in allowed_roles:
        allowed_roles.append(admin_role)
    if not allowed_roles:
        raise ValueError("At least one role is required")

    allowed_role_set = set(allowed_roles)
    tenant_dependency = require_tenant(tenant)

    async def _get_user(user: User = Depends(tenant_dependency)) -> User:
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


def require_admin(user: User = Depends(get_current_active_user)) -> User:
    """管理者権限を要求する依存関数

    Args:
        user: 現在のユーザ

    Returns:
        管理者ユーザ

    Raises:
        HTTPException: 403 管理者権限がない場合
    """
    if not user.has_role(UserRole.ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin role required",
        )
    return user


def require_user(user: User = Depends(get_current_active_user)) -> User:
    """ユーザ権限以上を要求する依存関数

    Args:
        user: 現在のユーザ

    Returns:
        ユーザ以上の権限を持つユーザ

    Raises:
        HTTPException: 403 ユーザ権限がない場合
    """
    if not user.has_role(UserRole.USER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User role or higher required",
        )
    return user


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
