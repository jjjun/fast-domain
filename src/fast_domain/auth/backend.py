"""Authentication backend configuration.

JWT認証バックエンドの設定と依存関数を提供。
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import Depends
from fastapi_users import FastAPIUsers
from fastapi_users.authentication import (
    AuthenticationBackend,
    BearerTransport,
    JWTStrategy,
)

from fast_domain.auth.manager import get_user_manager
from fast_domain.auth.models import User

logger = logging.getLogger(__name__)


def get_jwt_strategy() -> JWTStrategy:
    """JWT認証ストラテジーの取得

    Returns:
        JWTStrategy インスタンス
    """
    try:
        from fast_domain.config import config
        secret = config.auth.secret_key or "CHANGE_THIS_SECRET_KEY"
        algorithm = config.auth.algorithm
        lifetime_seconds = config.auth.access_token_expire_minutes * 60
    except ImportError:
        secret = "CHANGE_THIS_SECRET_KEY"
        algorithm = "HS256"
        lifetime_seconds = 30 * 60  # 30 minutes

    if secret == "CHANGE_THIS_SECRET_KEY":
        logger.warning(
            "Using default secret key for JWT. "
            "Please set config.auth.secret_key in production!"
        )

    return JWTStrategy(secret=secret, lifetime_seconds=lifetime_seconds, algorithm=algorithm)


def get_bearer_transport() -> BearerTransport:
    """Bearer token transport の取得

    Returns:
        BearerTransport インスタンス
    """
    try:
        from fast_domain.config import config
        token_url = config.auth.token_url
    except ImportError:
        # config が使えない場合はデフォルト値を使用
        token_url = "auth/login"

    return BearerTransport(tokenUrl=token_url)


# Bearer token transport (Authorization: Bearer <token>)
bearer_transport = get_bearer_transport()

# JWT authentication backend
auth_backend = AuthenticationBackend(
    name="jwt",
    transport=bearer_transport,
    get_strategy=get_jwt_strategy,
)

# FastAPI Users instance
fastapi_users = FastAPIUsers[User, int](
    get_user_manager,
    [auth_backend],
)

# Dependency: 現在のユーザを取得（認証必須）
current_user = fastapi_users.current_user()

# Dependency: 現在のアクティブユーザを取得
current_active_user = fastapi_users.current_user(active=True)

# Dependency: 現在のメール検証済みユーザを取得
current_verified_user = fastapi_users.current_user(active=True, verified=True)

# Dependency: 現在のスーパーユーザを取得
current_superuser = fastapi_users.current_user(active=True, superuser=True)
