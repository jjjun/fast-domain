"""Pydantic schemas for User model.

FastAPI Usersの基本スキーマを拡張し、ロール情報を含める。
認証エンドポイント用の明示的なリクエスト・レスポンススキーマも提供。
"""

from __future__ import annotations

from typing import Optional

from fastapi_users import schemas
from pydantic import BaseModel, ConfigDict, EmailStr, Field

from fast_domain.auth.models import UserRole


# =============================================================================
# 認証エンドポイント用の明示的なスキーマ
# =============================================================================


class LoginRequest(BaseModel):
    """ログインリクエスト

    OpenAPI スキーマを明示的に定義することで、
    クライアント開発者が迷わずに使えるようにする。
    """

    username: EmailStr = Field(
        ...,
        description="ログインID（メールアドレス）",
        examples=["user@example.com"],
    )
    password: str = Field(
        ...,
        min_length=8,
        description="パスワード（8文字以上）",
        examples=["password123"],
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "username": "user@example.com",
                "password": "password123",
            }
        }
    )


class TokenResponse(BaseModel):
    """認証トークンレスポンス

    JWT トークンを返す標準的なレスポンス形式。
    """

    access_token: str = Field(
        ...,
        description="JWT アクセストークン",
        examples=["eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."],
    )
    token_type: str = Field(
        default="bearer",
        description="トークンタイプ（常に bearer）",
        examples=["bearer"],
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gRG9lIiwiaWF0IjoxNTE2MjM5MDIyfQ.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c",
                "token_type": "bearer",
            }
        }
    )


class LogoutResponse(BaseModel):
    """ログアウトレスポンス

    ログアウト成功を示すレスポンス。
    """

    success: bool = Field(
        default=True,
        description="ログアウトが成功したか",
        examples=[True],
    )
    message: str = Field(
        default="Successfully logged out",
        description="成功メッセージ",
        examples=["Successfully logged out"],
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "success": True,
                "message": "Successfully logged out",
            }
        }
    )


class MeResponse(BaseModel):
    """現在のユーザー情報レスポンス

    /auth/me エンドポイントで返されるユーザー情報。
    """

    id: int = Field(..., description="ユーザーID", examples=[1])
    email: EmailStr = Field(..., description="メールアドレス", examples=["user@example.com"])
    role: str = Field(..., description="ユーザーロール", examples=["user"])
    is_active: bool = Field(..., description="アクティブか", examples=[True])
    is_superuser: bool = Field(..., description="スーパーユーザーか", examples=[False])
    is_verified: bool = Field(..., description="メール検証済みか", examples=[True])

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": 1,
                "email": "user@example.com",
                "role": "user",
                "is_active": True,
                "is_superuser": False,
                "is_verified": True,
            }
        },
    )


class ErrorResponse(BaseModel):
    """エラーレスポンス

    認証エラー時に返される標準的なエラーフォーマット。
    """

    detail: str = Field(
        ...,
        description="エラーの詳細メッセージ",
        examples=["Invalid credentials", "User not found"],
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "detail": "Invalid credentials",
            }
        }
    )


# =============================================================================
# FastAPI Users 用の基本スキーマ
# =============================================================================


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
