"""Authentication backend configuration.

JWT認証バックエンドの設定と依存関数を提供。
Bearer トークンと Cookie の両方をサポート。
"""

from __future__ import annotations

import logging
from typing import Optional, List

from fastapi import Depends
from fastapi_users import FastAPIUsers
from fastapi_users.authentication import (
    AuthenticationBackend,
    BearerTransport,
    CookieTransport,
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


def get_cookie_transport() -> CookieTransport:
    """Cookie transport の取得

    Returns:
        CookieTransport インスタンス
    """
    try:
        from fast_domain.config import config

        transport = CookieTransport(
            cookie_name=config.auth.cookie_name,
            cookie_max_age=config.auth.access_token_expire_minutes * 60,
            cookie_secure=config.auth.cookie_secure,
            cookie_httponly=config.auth.cookie_httponly,
            cookie_samesite=config.auth.cookie_samesite,
        )

        logger.info(
            f"Cookie transport configured: "
            f"name={config.auth.cookie_name}, "
            f"secure={config.auth.cookie_secure}, "
            f"httponly={config.auth.cookie_httponly}, "
            f"samesite={config.auth.cookie_samesite}"
        )

        return transport

    except ImportError:
        # Fallback: config が使えない場合
        logger.warning("Config not available, using default cookie settings")
        return CookieTransport(
            cookie_name="access_token",
            cookie_max_age=30 * 60,
            cookie_secure=False,
            cookie_httponly=True,
            cookie_samesite="lax",
        )


def get_auth_backends() -> List[AuthenticationBackend]:
    """認証バックエンドを動的に構築

    config.auth.enable_bearer と config.auth.enable_cookie に基づいて
    必要なバックエンドのみを生成する。

    Returns:
        有効な認証バックエンドのリスト
    """
    backends = []

    try:
        from fast_domain.config import config
        enable_bearer = config.auth.enable_bearer
        enable_cookie = config.auth.enable_cookie
    except (ImportError, AttributeError):
        # Fallback: Bearerのみ
        enable_bearer = True
        enable_cookie = False

    # Bearer認証バックエンド
    if enable_bearer:
        bearer_backend = AuthenticationBackend(
            name="jwt-bearer",
            transport=get_bearer_transport(),
            get_strategy=get_jwt_strategy,
        )
        backends.append(bearer_backend)
        logger.info("Bearer authentication backend enabled")

    # Cookie認証バックエンド
    if enable_cookie:
        cookie_backend = AuthenticationBackend(
            name="jwt-cookie",
            transport=get_cookie_transport(),
            get_strategy=get_jwt_strategy,
        )
        backends.append(cookie_backend)
        logger.info("Cookie authentication backend enabled")

    if not backends:
        logger.warning(
            "No authentication backends enabled! "
            "Enabling Bearer as fallback."
        )
        # 最低1つは有効にする（fallback）
        backends.append(
            AuthenticationBackend(
                name="jwt-bearer",
                transport=get_bearer_transport(),
                get_strategy=get_jwt_strategy,
            )
        )

    return backends


# 動的にバックエンドを生成
auth_backends = get_auth_backends()

# FastAPI Users instance
fastapi_users = FastAPIUsers[User, int](
    get_user_manager,
    auth_backends,
)

# Dependency: 現在のユーザを取得（認証必須）
current_user = fastapi_users.current_user()

# Dependency: 現在のアクティブユーザを取得
current_active_user = fastapi_users.current_user(active=True)

# Dependency: 現在のメール検証済みユーザを取得
current_verified_user = fastapi_users.current_user(active=True, verified=True)

# Dependency: 現在のスーパーユーザを取得
current_superuser = fastapi_users.current_user(active=True, superuser=True)
