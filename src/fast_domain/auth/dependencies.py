"""Authentication dependencies.

認証・認可に関する依存関数を提供。
"""

from __future__ import annotations

from typing import Optional

from fastapi import Depends, HTTPException, status

from fast_domain.auth.backend import (
    current_active_user,
    current_superuser,
    current_user,
    current_verified_user,
)
from fast_domain.auth.models import User, UserRole


# Re-export common dependencies
get_current_user = current_user
get_current_active_user = current_active_user
get_current_verified_user = current_verified_user
get_current_superuser = current_superuser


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
