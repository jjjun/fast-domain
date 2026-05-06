"""Unit tests for authentication schemas."""

import pytest
from pydantic import ValidationError

from fast_domain.auth.schemas import (
    AdminUserCreate,
    AdminUserUpdate,
    ErrorResponse,
    LoginRequest,
    LogoutResponse,
    ManagedUserRead,
    MeResponse,
    ProfileResponse,
    ProfileUpdateRequest,
    PublicUserCreate,
    RateLimitErrorResponse,
    TokenResponse,
    UserCreate,
    UserRead,
    UserUpdate,
)


class TestLoginRequest:
    def test_valid_login_request(self):
        request = LoginRequest(username="user@example.com", password="password123")
        assert request.username == "user@example.com"
        assert request.password == "password123"

    def test_invalid_email_format(self):
        with pytest.raises(ValidationError):
            LoginRequest(username="invalid-email", password="password123")

    def test_short_password(self):
        with pytest.raises(ValidationError):
            LoginRequest(username="user@example.com", password="short")


class TestTokenResponse:
    def test_valid_token_response(self):
        response = TokenResponse(
            access_token="eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
            token_type="bearer",
            expires_in=1800,
            expires_at="2026-05-06T12:34:56Z",
        )
        assert response.token_type == "bearer"
        assert response.expires_in == 1800
        assert response.expires_at == "2026-05-06T12:34:56Z"

    def test_default_token_type(self):
        response = TokenResponse(access_token="some_token")
        assert response.token_type == "bearer"
        assert response.expires_in is None
        assert response.expires_at is None


class TestLogoutResponse:
    def test_default_values(self):
        response = LogoutResponse()
        assert response.success is True
        assert response.message == "Successfully logged out"


class TestMeResponse:
    def test_valid_me_response(self):
        response = MeResponse(
            id=1,
            email="user@example.com",
            role="user",
            display_name="Test User",
            avatar_url="https://example.com/avatar.png",
            bio="Short profile bio.",
            is_active=True,
            is_superuser=False,
            is_verified=True,
        )
        assert response.display_name == "Test User"
        assert response.avatar_url == "https://example.com/avatar.png"
        assert response.bio == "Short profile bio."

    def test_from_user_model(self):
        from fast_domain.auth.models import User

        user = User(
            id=1,
            email="user@example.com",
            hashed_password="hashed",
            role="user",
            display_name="Test User",
            avatar_url=None,
            bio="Short profile bio.",
            is_active=True,
            is_superuser=False,
            is_verified=True,
        )

        response = MeResponse(
            id=user.id,
            email=user.email,
            role=user.role,
            display_name=user.display_name,
            avatar_url=user.avatar_url,
            bio=user.bio,
            is_active=user.is_active,
            is_superuser=user.is_superuser,
            is_verified=user.is_verified,
        )
        assert response.display_name == user.display_name

    def test_accepts_legacy_localhost_email(self):
        response = MeResponse(
            id=1,
            email="admin@localhost",
            role="admin",
            display_name="Local Admin",
            avatar_url=None,
            bio=None,
            is_active=True,
        )
        assert response.email == "admin@localhost"


class TestProfileSchemas:
    def test_profile_update_request(self):
        payload = ProfileUpdateRequest(display_name="Updated", avatar_url=None, bio="Updated bio")
        assert payload.display_name == "Updated"
        assert payload.avatar_url is None
        assert payload.bio == "Updated bio"

    def test_profile_response(self):
        response = ProfileResponse(
            id=1,
            email="user@example.com",
            display_name="Updated Name",
            avatar_url=None,
            bio="Updated bio",
        )
        assert response.display_name == "Updated Name"
        assert response.bio == "Updated bio"

    def test_profile_response_accepts_legacy_localhost_email(self):
        response = ProfileResponse(
            id=1,
            email="admin@localhost",
            display_name="Updated Name",
            avatar_url=None,
            bio=None,
        )
        assert response.email == "admin@localhost"


class TestManagedUserRead:
    def test_accepts_legacy_localhost_email(self):
        response = ManagedUserRead(
            id=1,
            email="admin@localhost",
            role="admin",
            display_name="Local Admin",
            avatar_url=None,
            bio=None,
            is_active=True,
        )
        assert response.email == "admin@localhost"


class TestUserSchemas:
    def test_public_user_create_omits_role(self):
        schema = PublicUserCreate.model_json_schema()
        assert "role" not in schema["properties"]

    def test_admin_user_create_requires_role(self):
        payload = AdminUserCreate(
            email="admin@example.com",
            password="password123",
            display_name="Admin User",
            role="admin",
        )
        assert payload.role == "admin"
        assert payload.is_active is True

    def test_admin_user_update_includes_role_and_is_active(self):
        schema = AdminUserUpdate.model_json_schema()
        assert "role" in schema["properties"]
        assert "is_active" in schema["properties"]

    def test_user_create_requires_display_name(self):
        with pytest.raises(ValidationError):
            UserCreate(email="user@example.com", password="password123")

    def test_user_create_accepts_profile_fields(self):
        payload = UserCreate(
            email="user@example.com",
            password="password123",
            display_name="Test User",
            avatar_url="https://example.com/avatar.png",
            bio="Short profile bio.",
        )
        assert payload.display_name == "Test User"
        assert payload.avatar_url == "https://example.com/avatar.png"
        assert payload.bio == "Short profile bio."

    def test_profile_bio_has_max_length(self):
        with pytest.raises(ValidationError):
            ProfileUpdateRequest(bio="x" * 1001)

    def test_user_read_includes_profile_fields(self):
        schema = UserRead.model_json_schema()
        assert "display_name" in schema["properties"]
        assert "avatar_url" in schema["properties"]
        assert "bio" in schema["properties"]

    def test_user_update_includes_profile_fields(self):
        schema = UserUpdate.model_json_schema()
        assert "display_name" in schema["properties"]
        assert "avatar_url" in schema["properties"]
        assert "bio" in schema["properties"]


class TestErrorResponse:
    def test_valid_error_response(self):
        response = ErrorResponse(detail="Invalid credentials")
        assert response.detail == "Invalid credentials"


class TestRateLimitErrorResponse:
    def test_valid_rate_limit_error_response(self):
        response = RateLimitErrorResponse(
            detail="Too many login attempts. Please try again later.",
            retry_after=300,
        )
        assert response.detail == "Too many login attempts. Please try again later."
        assert response.retry_after == 300

    def test_retry_after_must_be_positive(self):
        with pytest.raises(ValidationError):
            RateLimitErrorResponse(detail="Too many requests", retry_after=0)


class TestSchemaExamples:
    def test_me_response_example(self):
        schema = MeResponse.model_json_schema()
        example = schema["example"]
        assert example["display_name"] == "John Doe"
        assert "avatar_url" in example
        assert "bio" in example
