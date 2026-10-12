"""User model for fast-domain authentication."""

from __future__ import annotations

import secrets
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from fastapi_users_db_sqlalchemy import SQLAlchemyBaseUserTable
from repom.custom_types import UTCDateTime
from repom.database import Base as RepomBase
from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from fast_domain.auth.roles import role_satisfies


class UserRole(str, Enum):
    """Application roles."""

    ADMIN = "admin"
    USER = "user"


def generate_token_version() -> str:
    """Return a fresh marker for the user's current token generation."""
    return secrets.token_urlsafe(24)


class User(RepomBase, SQLAlchemyBaseUserTable[int]):
    """Default authentication user model."""

    __tablename__ = "auth_users"
    __table_args__ = (
        UniqueConstraint("tenant", "email", name="uq_auth_users_tenant_email"),
        # sqlite_autoincrement stops SQLite from reusing a deleted row's rowid for the
        # next inserted user; without it, a JWT issued to a deleted user can authenticate
        # as whichever account next receives the same id (see issue #387).
        {"extend_existing": True, "sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant: Mapped[str] = mapped_column(String(length=50), nullable=False)
    email: Mapped[str] = mapped_column(String(length=320), index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(length=1024), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_superuser: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    role: Mapped[str] = mapped_column(String(length=50), default=UserRole.USER.value, nullable=False)
    # Random per-row session generation marker embedded in issued JWTs and checked on
    # every request. A hard delete removes the row outright, and any account created
    # afterward -- whether or not it reuses the deleted row's id -- gets a fresh random
    # value here, so a token minted before the delete can never match again.
    token_version: Mapped[str] = mapped_column(
        String(length=64), nullable=False, default=generate_token_version
    )
    display_name: Mapped[str] = mapped_column(String(length=100), nullable=False)
    avatar_url: Mapped[Optional[str]] = mapped_column(String(length=500), nullable=True, default=None)
    bio: Mapped[Optional[str]] = mapped_column(String(length=1000), nullable=True, default=None)
    oauth_accounts: Mapped[list["OAuthAccount"]] = relationship(
        "fast_domain.auth.models.OAuthAccount",
        back_populates="user",
        lazy="raise",
        cascade="all, delete-orphan",
    )
    capabilities: Mapped[list["UserCapability"]] = relationship(
        "fast_domain.auth.models.UserCapability",
        back_populates="user",
        lazy="raise",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return (
            f"<User(id={self.id}, tenant='{self.tenant}', email='{self.email}', "
            f"role='{self.role}', display_name='{self.display_name}')>"
        )

    def has_role(self, required_role: str | UserRole) -> bool:
        """Check whether the user satisfies the requested role."""
        if isinstance(required_role, UserRole):
            required_role = required_role.value
        return role_satisfies(self.role, required_role)


class UserCapability(RepomBase):
    """Boolean capability assigned to an individual authentication user."""

    __tablename__ = "auth_user_capabilities"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "name",
            name="uq_auth_user_capabilities_user_id_name",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("auth_users.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(length=64), nullable=False)
    value: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
    user: Mapped[User] = relationship(User, back_populates="capabilities")


def revoke_user_tokens(user: User) -> None:
    """Invalidate every token issued for ``user`` by rotating its version."""
    user.token_version = generate_token_version()


class OAuthAccount(RepomBase):
    """External identity linked to an existing authentication user."""

    __tablename__ = "auth_oauth_accounts"
    __table_args__ = (
        UniqueConstraint(
            "tenant",
            "provider",
            "subject",
            name="uq_auth_oauth_accounts_tenant_provider_subject",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("auth_users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tenant: Mapped[str] = mapped_column(String(length=50), nullable=False)
    provider: Mapped[str] = mapped_column(String(length=32), nullable=False)
    subject: Mapped[str] = mapped_column(String(length=255), nullable=False)
    email: Mapped[Optional[str]] = mapped_column(String(length=320), nullable=True)
    linked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    last_login_at: Mapped[Optional[datetime]] = mapped_column(
        UTCDateTime,
        nullable=True,
    )

    user: Mapped[User] = relationship(User, back_populates="oauth_accounts")
