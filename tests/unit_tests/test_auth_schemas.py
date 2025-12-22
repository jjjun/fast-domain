"""Unit tests for authentication schemas.

明示的な認証スキーマ（LoginRequest, TokenResponse, etc.）をテスト。
"""

import pytest
from pydantic import ValidationError

from fast_domain.auth.schemas import (
    ErrorResponse,
    LoginRequest,
    LogoutResponse,
    MeResponse,
    TokenResponse,
)


class TestLoginRequest:
    """LoginRequest スキーマのテスト"""

    def test_valid_login_request(self):
        """有効なログインリクエスト"""
        request = LoginRequest(
            username="user@example.com",
            password="password123",
        )
        assert request.username == "user@example.com"
        assert request.password == "password123"

    def test_invalid_email_format(self):
        """無効なメールフォーマット"""
        with pytest.raises(ValidationError):
            LoginRequest(
                username="invalid-email",
                password="password123",
            )

    def test_short_password(self):
        """短すぎるパスワード（8文字未満）"""
        with pytest.raises(ValidationError):
            LoginRequest(
                username="user@example.com",
                password="short",  # 8文字未満
            )

    def test_missing_fields(self):
        """必須フィールドがない場合"""
        with pytest.raises(ValidationError):
            LoginRequest(username="user@example.com")  # password がない


class TestTokenResponse:
    """TokenResponse スキーマのテスト"""

    def test_valid_token_response(self):
        """有効なトークンレスポンス"""
        response = TokenResponse(
            access_token="eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
            token_type="bearer",
        )
        assert response.access_token == "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."
        assert response.token_type == "bearer"

    def test_default_token_type(self):
        """token_type のデフォルト値"""
        response = TokenResponse(
            access_token="some_token",
        )
        assert response.token_type == "bearer"

    def test_missing_access_token(self):
        """access_token がない場合"""
        with pytest.raises(ValidationError):
            TokenResponse(token_type="bearer")  # access_token がない


class TestLogoutResponse:
    """LogoutResponse スキーマのテスト"""

    def test_valid_logout_response(self):
        """有効なログアウトレスポンス"""
        response = LogoutResponse(
            success=True,
            message="Successfully logged out",
        )
        assert response.success is True
        assert response.message == "Successfully logged out"

    def test_default_values(self):
        """デフォルト値"""
        response = LogoutResponse()
        assert response.success is True
        assert response.message == "Successfully logged out"


class TestMeResponse:
    """MeResponse スキーマのテスト"""

    def test_valid_me_response(self):
        """有効な現在のユーザー情報レスポンス"""
        response = MeResponse(
            id=1,
            email="user@example.com",
            role="user",
            is_active=True,
            is_superuser=False,
            is_verified=True,
        )
        assert response.id == 1
        assert response.email == "user@example.com"
        assert response.role == "user"
        assert response.is_active is True
        assert response.is_superuser is False
        assert response.is_verified is True

    def test_missing_required_fields(self):
        """必須フィールドがない場合"""
        with pytest.raises(ValidationError):
            MeResponse(
                id=1,
                email="user@example.com",
                # role, is_active, is_superuser, is_verified がない
            )

    def test_from_user_model(self):
        """User モデルから変換"""
        from fast_domain.auth.models import User

        user = User(
            id=1,
            email="user@example.com",
            hashed_password="hashed",
            role="user",
            is_active=True,
            is_superuser=False,
            is_verified=True,
        )

        response = MeResponse(
            id=user.id,
            email=user.email,
            role=user.role,
            is_active=user.is_active,
            is_superuser=user.is_superuser,
            is_verified=user.is_verified,
        )

        assert response.id == user.id
        assert response.email == user.email
        assert response.role == user.role


class TestErrorResponse:
    """ErrorResponse スキーマのテスト"""

    def test_valid_error_response(self):
        """有効なエラーレスポンス"""
        response = ErrorResponse(
            detail="Invalid credentials",
        )
        assert response.detail == "Invalid credentials"

    def test_missing_detail(self):
        """detail がない場合"""
        with pytest.raises(ValidationError):
            ErrorResponse()  # detail がない


class TestSchemaExamples:
    """スキーマの example が正しく設定されているかテスト"""

    def test_login_request_example(self):
        """LoginRequest の example"""
        schema = LoginRequest.model_json_schema()
        assert "example" in schema
        example = schema["example"]
        assert example["username"] == "user@example.com"
        assert example["password"] == "password123"

    def test_token_response_example(self):
        """TokenResponse の example"""
        schema = TokenResponse.model_json_schema()
        assert "example" in schema
        example = schema["example"]
        assert "access_token" in example
        assert example["token_type"] == "bearer"

    def test_logout_response_example(self):
        """LogoutResponse の example"""
        schema = LogoutResponse.model_json_schema()
        assert "example" in schema
        example = schema["example"]
        assert example["success"] is True
        assert "message" in example

    def test_me_response_example(self):
        """MeResponse の example"""
        schema = MeResponse.model_json_schema()
        assert "example" in schema
        example = schema["example"]
        assert example["id"] == 1
        assert example["email"] == "user@example.com"
        assert example["role"] == "user"

    def test_error_response_example(self):
        """ErrorResponse の example"""
        schema = ErrorResponse.model_json_schema()
        assert "example" in schema
        example = schema["example"]
        assert "detail" in example
