"""User model for fast-domain authentication.

FastAPI Usersとrepomを統合したUserモデル定義。
"""

from __future__ import annotations

from enum import Enum
from typing import Optional

from fastapi_users_db_sqlalchemy import SQLAlchemyBaseUserTable
from sqlalchemy import Boolean, Column, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

try:
    from repom.database import Base as RepomBase
except ImportError:
    # テスト環境や repom がない場合のフォールバック
    from sqlalchemy.ext.declarative import declarative_base
    RepomBase = declarative_base()


class UserRole(str, Enum):
    """ユーザロール定義"""
    ADMIN = "admin"
    USER = "user"
    GUEST = "guest"


class User(RepomBase, SQLAlchemyBaseUserTable[int]):
    """ユーザモデル

    repom の Base と FastAPI Users の SQLAlchemyBaseUserTable を統合。

    Attributes:
        id: ユーザID（primary_key）
        email: メールアドレス（一意）
        hashed_password: ハッシュ化されたパスワード
        is_active: アクティブフラグ（無効化されたユーザはログイン不可）
        is_superuser: スーパーユーザフラグ（全権限）
        is_verified: メール検証済みフラグ
        role: ユーザロール（admin, user, guest）
        created_at: 作成日時（自動）
        updated_at: 更新日時（自動）
    """

    __tablename__ = "auth_users"  # 既存のテストモデルと競合しないように変更
    __table_args__ = {"extend_existing": True}  # テスト時の再定義を許可

    # Primary key（SQLAlchemyBaseUserTable が期待）
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # FastAPI Users required fields
    email: Mapped[str] = mapped_column(String(length=320), unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(length=1024), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_superuser: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Custom fields
    role: Mapped[str] = mapped_column(String(length=50), default=UserRole.USER.value, nullable=False)

    def __repr__(self) -> str:
        return f"<User(id={self.id}, email='{self.email}', role='{self.role}')>"

    def has_role(self, required_role: str | UserRole) -> bool:
        """ユーザが指定されたロールを持つか確認

        Args:
            required_role: 必要なロール

        Returns:
            ロールを持つ場合True
        """
        if isinstance(required_role, UserRole):
            required_role = required_role.value

        # スーパーユーザは全ロールを持つとみなす
        if self.is_superuser:
            return True

        # ロール階層: admin > user > guest
        role_hierarchy = {
            UserRole.ADMIN.value: 3,
            UserRole.USER.value: 2,
            UserRole.GUEST.value: 1,
        }

        user_level = role_hierarchy.get(self.role, 0)
        required_level = role_hierarchy.get(required_role, 999)

        return user_level >= required_level
