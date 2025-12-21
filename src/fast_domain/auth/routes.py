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
    try:
        from fast_domain.config import config
        base_path = config.auth.base_path
        allow_registration = config.auth.allow_user_registration
    except ImportError:
        # config が使えない場合はデフォルト値を使用
        base_path = "/auth"
        allow_registration = True

    auth_router = APIRouter(prefix=base_path, tags=["Authentication"])

    # Register endpoint (POST /auth/register)
    if allow_registration:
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
