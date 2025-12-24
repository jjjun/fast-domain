"""Authentication routes.

FastAPI Usersの認証エンドポイントを提供。
明示的なスキーマ定義により、OpenAPI ドキュメントを充実させる。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm

from fast_domain.auth.backend import (
    auth_backends,
    current_active_user,
    fastapi_users,
    get_jwt_strategy,
)
from fast_domain.auth.manager import get_user_manager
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
    # 統一ログイン/ログアウトエンドポイント（Bearer + Cookie ハイブリッド）
    # =========================================================================

    @auth_router.post(
        "/login",
        response_model=TokenResponse,
        status_code=status.HTTP_200_OK,
        responses={
            400: {"model": ErrorResponse, "description": "Invalid credentials"},
        },
        summary="統一ログインエンドポイント",
        description=(
            "Bearer トークンをレスポンスボディで返し、"
            "Cookie 認証が有効な場合は Cookie にもトークンをセットします。\n"
            "- API クライアント: レスポンスボディの access_token を使用\n"
            "- ブラウザ: Cookie が自動的に送信される"
        ),
    )
    async def login(
        response: Response,
        form_data: OAuth2PasswordRequestForm = Depends(),
        user_manager=Depends(get_user_manager),
    ) -> TokenResponse:
        """統一ログインエンドポイント

        Bearer トークン + Cookie の両方に対応。
        """
        # ユーザー認証
        user = await user_manager.authenticate(form_data)

        if user is None or not user.is_active:
            raise HTTPException(
                status_code=400,
                detail="LOGIN_BAD_CREDENTIALS",
            )

        # JWT トークン生成
        strategy = get_jwt_strategy()
        token = await strategy.write_token(user)

        # Cookie 認証が有効な場合、Cookie にセット
        try:
            from fast_domain.config import config

            if config.auth.enable_cookie:
                response.set_cookie(
                    key=config.auth.cookie_name,
                    value=token,
                    max_age=config.auth.access_token_expire_minutes * 60,
                    httponly=config.auth.cookie_httponly,
                    secure=config.auth.cookie_secure,
                    samesite=config.auth.cookie_samesite,
                )
        except (ImportError, AttributeError):
            pass

        return TokenResponse(access_token=token, token_type="bearer")

    @auth_router.post(
        "/logout",
        response_model=LogoutResponse,
        status_code=status.HTTP_200_OK,
        summary="統一ログアウトエンドポイント",
        description="Cookie をクリアします。",
    )
    async def logout(response: Response) -> LogoutResponse:
        """統一ログアウトエンドポイント

        Cookie をクリア。
        """
        try:
            from fast_domain.config import config

            if config.auth.enable_cookie:
                response.delete_cookie(
                    key=config.auth.cookie_name,
                    httponly=config.auth.cookie_httponly,
                    secure=config.auth.cookie_secure,
                    samesite=config.auth.cookie_samesite,
                )
        except (ImportError, AttributeError):
            pass

        return LogoutResponse(success=True, message="Successfully logged out")

    # =========================================================================
    # FastAPI Users のデフォルトエンドポイント
    # =========================================================================

    # Register endpoint (POST /auth/register)
    if allow_registration:
        auth_router.include_router(
            fastapi_users.get_register_router(UserRead, UserCreate),
        )

    # User management endpoints (PATCH /auth/me, GET /auth/{id})
    auth_router.include_router(
        fastapi_users.get_users_router(UserRead, UserUpdate),
        prefix="/users",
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
