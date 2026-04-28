"""Pydantic schemas for authentication."""

from __future__ import annotations

from typing import Optional

from fastapi_users import schemas
from pydantic import BaseModel, ConfigDict, EmailStr, Field

from fast_domain.auth.models import UserRole


class LoginRequest(BaseModel):
    """Explicit login request schema for OpenAPI."""

    username: EmailStr = Field(
        ...,
        description="Login identifier (email address).",
        examples=["user@example.com"],
    )
    password: str = Field(
        ...,
        min_length=8,
        description="Plain text password.",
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
    """Token response returned by login."""

    access_token: str = Field(..., description="JWT access token.")
    token_type: str = Field(default="bearer", description="Token type.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
                "token_type": "bearer",
            }
        }
    )


class LogoutResponse(BaseModel):
    """Logout response."""

    success: bool = Field(default=True, description="Whether logout succeeded.")
    message: str = Field(default="Successfully logged out", description="Result message.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "success": True,
                "message": "Successfully logged out",
            }
        }
    )


class MeResponse(BaseModel):
    """Current user response schema."""

    id: int = Field(..., description="User id.", examples=[1])
    email: str = Field(..., description="User email.", examples=["user@example.com"])
    role: str = Field(..., description="User role.", examples=["user"])
    display_name: str = Field(..., min_length=1, max_length=100, description="Public display name.")
    avatar_url: Optional[str] = Field(
        default=None,
        max_length=500,
        description="Profile image URL.",
        examples=["https://example.com/avatar.png", None],
    )
    bio: Optional[str] = Field(default=None, max_length=1000, description="Public profile bio.")
    is_active: bool = Field(..., description="Whether the user is active.", examples=[True])

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": 1,
                "email": "user@example.com",
                "role": "user",
                "display_name": "John Doe",
                "avatar_url": "https://example.com/avatar.png",
                "bio": "I build useful web applications.",
                "is_active": True,
            }
        },
    )


class ErrorResponse(BaseModel):
    """Error response schema."""

    detail: str = Field(..., description="Error detail.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "detail": "Invalid credentials",
            }
        }
    )


class UserRead(schemas.BaseUser[int]):
    """User read schema for FastAPI Users."""

    role: str = Field(default=UserRole.USER.value, description="User role.")
    display_name: str = Field(..., min_length=1, max_length=100, description="Public display name.")
    avatar_url: Optional[str] = Field(default=None, max_length=500, description="Profile image URL.")
    bio: Optional[str] = Field(default=None, max_length=1000, description="Public profile bio.")

    model_config = ConfigDict(from_attributes=True)


class ManagedUserRead(BaseModel):
    """Read schema for managed user APIs without FastAPI Users internals."""

    id: int = Field(..., description="User id.", examples=[1])
    email: str = Field(..., description="User email.", examples=["user@example.com"])
    role: str = Field(..., description="User role.", examples=["user"])
    display_name: str = Field(..., min_length=1, max_length=100, description="Public display name.")
    avatar_url: Optional[str] = Field(default=None, max_length=500, description="Profile image URL.")
    bio: Optional[str] = Field(default=None, max_length=1000, description="Public profile bio.")
    is_active: bool = Field(..., description="Whether the user is active.", examples=[True])

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": 1,
                "email": "user@example.com",
                "role": "user",
                "display_name": "John Doe",
                "avatar_url": "https://example.com/avatar.png",
                "bio": "I build useful web applications.",
                "is_active": True,
            }
        },
    )


class UserCreate(schemas.BaseUserCreate):
    """User create schema for FastAPI Users."""

    email: EmailStr
    password: str = Field(min_length=8, description="Plain text password.")
    display_name: str = Field(..., min_length=1, max_length=100, description="Public display name.")
    avatar_url: Optional[str] = Field(default=None, max_length=500, description="Profile image URL.")
    bio: Optional[str] = Field(default=None, max_length=1000, description="Public profile bio.")
    role: Optional[str] = Field(default=None, description="User role.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "email": "user@example.com",
                "password": "strongpassword123",
                "display_name": "John Doe",
                "avatar_url": "https://example.com/avatar.png",
                "bio": "I build useful web applications.",
                "role": "user",
            }
        }
    )


class PublicUserCreate(BaseModel):
    """Public registration schema for general users."""

    email: EmailStr
    password: str = Field(min_length=8, description="Plain text password.")
    display_name: str = Field(..., min_length=1, max_length=100, description="Public display name.")
    avatar_url: Optional[str] = Field(default=None, max_length=500, description="Profile image URL.")
    bio: Optional[str] = Field(default=None, max_length=1000, description="Public profile bio.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "email": "user@example.com",
                "password": "strongpassword123",
                "display_name": "John Doe",
                "avatar_url": "https://example.com/avatar.png",
                "bio": "I build useful web applications.",
            }
        }
    )


class AdminUserCreate(BaseModel):
    """Admin-only user creation schema."""

    email: EmailStr
    password: str = Field(min_length=8, description="Plain text password.")
    display_name: str = Field(..., min_length=1, max_length=100, description="Public display name.")
    role: str = Field(..., min_length=1, max_length=50, description="User role.")
    avatar_url: Optional[str] = Field(default=None, max_length=500, description="Profile image URL.")
    bio: Optional[str] = Field(default=None, max_length=1000, description="Public profile bio.")
    is_active: bool = Field(default=True, description="Whether the user is active.")

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "email": "editor@example.com",
                "password": "strongpassword123",
                "display_name": "Editor User",
                "role": "editor",
                "avatar_url": "https://example.com/avatar.png",
                "bio": "I help manage editorial workflows.",
                "is_active": True,
            }
        }
    )


class UserUpdate(schemas.BaseUserUpdate):
    """User update schema for FastAPI Users."""

    password: Optional[str] = Field(default=None, min_length=8, description="New password.")
    email: Optional[EmailStr] = Field(default=None, description="New email.")
    role: Optional[str] = Field(default=None, description="New role.")
    display_name: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=100,
        description="New public display name.",
    )
    avatar_url: Optional[str] = Field(default=None, max_length=500, description="New profile image URL.")
    bio: Optional[str] = Field(default=None, max_length=1000, description="New public profile bio.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "email": "newemail@example.com",
                "password": "newpassword123",
                "role": "admin",
                "display_name": "Updated Name",
                "avatar_url": "https://example.com/new-avatar.png",
                "bio": "Updated profile bio.",
            }
        }
    )


class AdminUserUpdate(BaseModel):
    """Admin-only user update schema."""

    display_name: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=100,
        description="New public display name.",
    )
    role: Optional[str] = Field(default=None, min_length=1, max_length=50, description="New role.")
    is_active: Optional[bool] = Field(default=None, description="Whether the user is active.")
    avatar_url: Optional[str] = Field(default=None, max_length=500, description="Profile image URL.")
    bio: Optional[str] = Field(default=None, max_length=1000, description="Public profile bio.")

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "example": {
                "display_name": "Updated Name",
                "role": "support",
                "is_active": True,
                "avatar_url": "https://example.com/new-avatar.png",
                "bio": "Updated support profile.",
            }
        }
    )


class ProfileResponse(BaseModel):
    """Profile response schema."""

    id: int = Field(..., description="User id.", examples=[1])
    email: str = Field(..., description="User email.", examples=["user@example.com"])
    display_name: str = Field(..., min_length=1, max_length=100, description="Public display name.")
    avatar_url: Optional[str] = Field(default=None, max_length=500, description="Profile image URL.")
    bio: Optional[str] = Field(default=None, max_length=1000, description="Public profile bio.")

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": 1,
                "email": "user@example.com",
                "display_name": "John Doe",
                "avatar_url": "https://example.com/avatar.png",
                "bio": "I build useful web applications.",
            }
        },
    )


class ProfileUpdateRequest(BaseModel):
    """Profile update payload."""

    display_name: Optional[str] = Field(
        default=None,
        min_length=1,
        max_length=100,
        description="New public display name.",
    )
    avatar_url: Optional[str] = Field(default=None, max_length=500, description="New profile image URL.")
    bio: Optional[str] = Field(default=None, max_length=1000, description="New public profile bio.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "display_name": "Updated Name",
                "avatar_url": "https://example.com/new-avatar.png",
                "bio": "Updated profile bio.",
            }
        }
    )
