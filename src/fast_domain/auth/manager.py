"""FastAPI Users manager configuration.

ユーザ管理のコアロジック（作成時の処理、検証など）を定義。
"""

from __future__ import annotations

import logging
from typing import AsyncGenerator, Optional

from fastapi import Depends, Request
from fastapi_users import BaseUserManager, IntegerIDMixin
from fastapi_users_db_sqlalchemy import SQLAlchemyUserDatabase
from fastapi_users.password import PasswordHelper
from passlib.context import CryptContext
from sqlalchemy.ext.asyncio import AsyncSession

from repom.database import get_async_db_session
from fast_domain.auth.models import User, UserRole

logger = logging.getLogger(__name__)


def get_password_helper() -> PasswordHelper:
    """パスワードヘルパーの取得

    config.auth.password_hash_scheme に基づいてパスワードハッシュアルゴリズムを設定。
    デフォルトは argon2（bcrypt 4.x の警告を回避）。

    Returns:
        PasswordHelper インスタンス
    """
    try:
        from fast_domain.config import config
        scheme = config.auth.password_hash_scheme
    except (ImportError, AttributeError):
        scheme = "argon2"  # デフォルトは argon2

    pwd_context = CryptContext(schemes=[scheme], deprecated="auto")
    return PasswordHelper(pwd_context)


class UserManager(IntegerIDMixin, BaseUserManager[User, int]):
    """ユーザ管理クラス

    FastAPI Usersのユーザ管理機能を実装。
    ユーザ作成時の処理、パスワードリセット時の処理などをカスタマイズ可能。
    """

    reset_password_token_secret: str
    verification_token_secret: str

    def __init__(
        self,
        user_db: SQLAlchemyUserDatabase,
        reset_password_token_secret: str,
        verification_token_secret: str,
        password_helper: Optional[PasswordHelper] = None,
    ):
        super().__init__(user_db, password_helper)
        self.reset_password_token_secret = reset_password_token_secret
        self.verification_token_secret = verification_token_secret

    async def on_after_register(self, user: User, request: Optional[Request] = None):
        """ユーザ登録後の処理

        Args:
            user: 登録されたユーザ
            request: HTTPリクエスト（オプション）
        """
        logger.info(f"User {user.id} ({user.email}) has registered with role '{user.role}'")

    async def on_after_forgot_password(
        self, user: User, token: str, request: Optional[Request] = None
    ):
        """パスワードリセット要求後の処理

        Args:
            user: ユーザ
            token: リセットトークン
            request: HTTPリクエスト（オプション）
        """
        logger.info(f"User {user.id} has requested password reset")

    async def on_after_request_verify(
        self, user: User, token: str, request: Optional[Request] = None
    ):
        """メール検証要求後の処理

        Args:
            user: ユーザ
            token: 検証トークン
            request: HTTPリクエスト（オプション）
        """
        logger.info(f"User {user.id} has requested email verification")

    async def create(
        self,
        user_create,
        safe: bool = False,
        request: Optional[Request] = None,
    ) -> User:
        """ユーザ作成処理をオーバーライド

        デフォルトロールの適用を行う。

        Args:
            user_create: ユーザ作成スキーマ
            safe: セーフモード（スーパーユーザフラグを無視）
            request: HTTPリクエスト（オプション）

        Returns:
            作成されたユーザ
        """
        # ロールが指定されていない場合、config からデフォルトロールを適用
        if not user_create.role:
            try:
                from fast_domain.config import config
                user_create.role = config.auth.default_user_role
            except ImportError:
                user_create.role = UserRole.USER.value

        return await super().create(user_create, safe=safe, request=request)


async def get_user_db(
    session: AsyncSession = Depends(get_async_db_session)
) -> AsyncGenerator[SQLAlchemyUserDatabase, None]:
    """ユーザデータベース依存関数

    デフォルトで repom の非同期セッション (get_async_db_session) を使用します。
    repom が自動的にトランザクション管理（commit/rollback/close）を行います。

    カスタムセッションが必要な場合は app.dependency_overrides で上書き可能です。

    Args:
        session: AsyncSession (デフォルト: repom の get_async_db_session)

    Yields:
        SQLAlchemyUserDatabase: FastAPI Users のユーザーデータベース

    Example (カスタマイズ):
        >>> from fast_domain.auth.manager import get_user_db
        >>> 
        >>> async def my_custom_get_user_db():
        >>>     # カスタムセッション実装
        >>>     async for session in my_session_factory():
        >>>         yield SQLAlchemyUserDatabase(session, User)
        >>> 
        >>> app.dependency_overrides[get_user_db] = my_custom_get_user_db
    """
    yield SQLAlchemyUserDatabase(session, User)


async def get_user_manager(user_db: SQLAlchemyUserDatabase = Depends(get_user_db)):
    """ユーザマネージャー依存関数

    Args:
        user_db: ユーザデータベース

    Yields:
        UserManager インスタンス
    """
    try:
        from fast_domain.config import config
        secret = config.auth.secret_key or "CHANGE_THIS_SECRET_KEY"
    except ImportError:
        secret = "CHANGE_THIS_SECRET_KEY"

    # カスタムパスワードヘルパーを使用（config から scheme を読み取り）
    password_helper = get_password_helper()

    yield UserManager(
        user_db,
        reset_password_token_secret=secret,
        verification_token_secret=secret,
        password_helper=password_helper,
    )
