"""Pydantic schemas for User model.

FastAPI Usersの基本スキーマを拡張し、ロール情報を含める。
"""

from __future__ import annotations

from typing import Optional

from fastapi_users import schemas
from pydantic import ConfigDict, EmailStr, Field

from fast_domain.auth.models import UserRole


class UserRead(schemas.BaseUser[int]):
    """ユーザ読み取りスキーマ（レスポンス用）

    パスワード情報を含まない、安全なユーザ情報。
    """

    role: str = Field(default=UserRole.USER.value, description="ユーザロール")

    model_config = ConfigDict(from_attributes=True)


class UserCreate(schemas.BaseUserCreate):
    """ユーザ作成スキーマ（リクエスト用）

    新規ユーザ登録時に使用。
    """

    email: EmailStr
    password: str = Field(min_length=8, description="パスワード（8文字以上）")
    role: Optional[str] = Field(default=None, description="ユーザロール（未指定時はデフォルト）")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "email": "user@example.com",
                "password": "strongpassword123",
                "role": "user",
            }
        }
    )


class UserUpdate(schemas.BaseUserUpdate):
    """ユーザ更新スキーマ（リクエスト用）

    ユーザ情報の更新に使用。
    """

    password: Optional[str] = Field(default=None, min_length=8, description="新しいパスワード（8文字以上）")
    email: Optional[EmailStr] = Field(default=None, description="新しいメールアドレス")
    role: Optional[str] = Field(default=None, description="新しいロール")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "email": "newemail@example.com",
                "password": "newpassword123",
                "role": "admin",
            }
        }
    )
