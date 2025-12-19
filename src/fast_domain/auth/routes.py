"""Authentication routes.

FastAPI Usersの認証エンドポイントを提供。
"""

from __future__ import annotations

from fastapi import APIRouter

from fast_domain.auth.backend import auth_backend, fastapi_users
from fast_domain.auth.schemas import UserCreate, UserRead, UserUpdate

router = APIRouter()


def create_auth_router() -> APIRouter:
    """認証ルーターの作成

    Returns:
        認証エンドポイントを含むAPIRouter
    """
    auth_router = APIRouter(prefix="/auth", tags=["Authentication"])

    # Register endpoint (POST /auth/register)
    try:
        from fast_domain.config import config
        if config.auth.allow_user_registration:
            auth_router.include_router(
                fastapi_users.get_register_router(UserRead, UserCreate),
            )
    except ImportError:
        # config が使えない場合はデフォルトで登録を許可
        auth_router.include_router(
            fastapi_users.get_register_router(UserRead, UserCreate),
        )

    # Login/Logout endpoints (POST /auth/login, POST /auth/logout)
    auth_router.include_router(
        fastapi_users.get_auth_router(auth_backend),
    )

    # User management endpoints (GET /auth/me, PATCH /auth/me)
    auth_router.include_router(
        fastapi_users.get_users_router(UserRead, UserUpdate),
    )

    return auth_router


# デフォルトルーター（fast-domainのアプリに自動登録される）
router = create_auth_router()
