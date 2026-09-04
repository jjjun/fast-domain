"""User model for fast-domain authentication."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from fastapi_users_db_sqlalchemy import SQLAlchemyBaseUserTable
from repom.database import Base as RepomBase
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship


class UserRole(str, Enum):
    """Application roles."""

    ADMIN = "admin"
    USER = "user"


class User(RepomBase, SQLAlchemyBaseUserTable[int]):
    """Default authentication user model."""

    __tablename__ = "auth_users"
    __table_args__ = (
        UniqueConstraint("tenant", "email", name="uq_auth_users_tenant_email"),
        {"extend_existing": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant: Mapped[str] = mapped_column(String(length=50), nullable=False, default="default")
    email: Mapped[str] = mapped_column(String(length=320), index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(length=1024), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_superuser: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    role: Mapped[str] = mapped_column(String(length=50), default=UserRole.USER.value, nullable=False)
    display_name: Mapped[str] = mapped_column(String(length=100), nullable=False)
    avatar_url: Mapped[Optional[str]] = mapped_column(String(length=500), nullable=True, default=None)
    bio: Mapped[Optional[str]] = mapped_column(String(length=1000), nullable=True, default=None)
    oauth_accounts: Mapped[list["OAuthAccount"]] = relationship(
        "fast_domain.auth.models.OAuthAccount",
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

        role_hierarchy = {
            UserRole.ADMIN.value: 2,
            UserRole.USER.value: 1,
        }

        user_level = role_hierarchy.get(self.role, 0)
        required_level = role_hierarchy.get(required_role, 999)
        return user_level >= required_level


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
    tenant: Mapped[str] = mapped_column(String(length=50), nullable=False, default="default")
    provider: Mapped[str] = mapped_column(String(length=32), nullable=False)
    subject: Mapped[str] = mapped_column(String(length=255), nullable=False)
    email: Mapped[Optional[str]] = mapped_column(String(length=320), nullable=True)
    linked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    last_login_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    user: Mapped[User] = relationship(User, back_populates="oauth_accounts")
