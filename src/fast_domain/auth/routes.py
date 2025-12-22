"""Authentication routes.

FastAPI Usersの認証エンドポイントを提供。
明示的なスキーマ定義により、OpenAPI ドキュメントを充実させる。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm

from fast_domain.auth.backend import (
    auth_backend,
    current_active_user,
    fastapi_users,
)
from fast_domain.auth.models import User
from fast_domain.auth.schemas import (
    ErrorResponse,
    LoginRequest,
    LogoutResponse,
    MeResponse,
    TokenResponse,
    UserCreate,
    UserRead,
    UserUpdate,
)

router = APIRouter()


def create_auth_router() -> APIRouter:
    """認証ルーターの作成

    明示的なスキーマを使った認証エンドポイントを提供し、
    OpenAPI ドキュメントを充実させる。

    Returns:
        認証エンドポイントを含むAPIRouter
    """
    try:
        from fast_domain.config import config

        base_path = config.auth.base_path
        allow_registration = config.auth.allow_user_registration
    except ImportError:
        # config が使えない場合はデフォルト値を使用
        base_path = "/auth"
        allow_registration = True

    auth_router = APIRouter(prefix=base_path, tags=["Authentication"])

    # =========================================================================
    # FastAPI Users のデフォルトエンドポイントを使用
    # (明示的なスキーマラッパーは /docs に表示されないため、一旦保留)
    # =========================================================================

    # Register endpoint (POST /auth/register)
    if allow_registration:
        auth_router.include_router(
            fastapi_users.get_register_router(UserRead, UserCreate),
        )

    # Login/Logout endpoints (POST /auth/login, POST /auth/logout)
    # FastAPI Users の get_auth_router を直接使用
    # （TokenResponse スキーマは自動的に生成される）
    auth_router.include_router(
        fastapi_users.get_auth_router(auth_backend),
        prefix="",  # /auth/login, /auth/logout
    )

    # User management endpoints (GET /auth/me, PATCH /auth/me)
    auth_router.include_router(
        fastapi_users.get_users_router(UserRead, UserUpdate),
        prefix="/users",  # /auth/users/me, /auth/users/{id}
    )

    # =========================================================================
    # 明示的なスキーマを使ったカスタムエンドポイント（追加）
    # =========================================================================

    @auth_router.get(
        "/me",
        response_model=MeResponse,
        status_code=status.HTTP_200_OK,
        responses={
            401: {"model": ErrorResponse, "description": "Not authenticated"},
        },
        summary="現在のユーザー情報取得（明示的スキーマ）",
        description="認証トークンを使って現在のユーザー情報を取得します。/auth/users/me のエイリアス。",
    )
    async def me(
        user: User = Depends(current_active_user),
    ) -> MeResponse:
        """現在のユーザー情報エンドポイント（明示的スキーマ）

        /auth/users/me と同じ機能だが、より分かりやすいパスとスキーマを提供。
        """
        return MeResponse(
            id=user.id,
            email=user.email,
            role=user.role,
            is_active=user.is_active,
            is_superuser=user.is_superuser,
            is_verified=user.is_verified,
        )

    return auth_router


# デフォルトルーター（fast-domainのアプリに自動登録される）
router = create_auth_router()
