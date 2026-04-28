"""User model for fast-domain authentication."""

from __future__ import annotations

from enum import Enum
from typing import Optional

from fastapi_users_db_sqlalchemy import SQLAlchemyBaseUserTable
from sqlalchemy import Boolean, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

try:
    from repom.database import Base as RepomBase
except ImportError:
    from sqlalchemy.ext.declarative import declarative_base

    RepomBase = declarative_base()


class UserRole(str, Enum):
    """Application roles."""

    ADMIN = "admin"
    USER = "user"
    GUEST = "guest"


class User(RepomBase, SQLAlchemyBaseUserTable[int]):
    """Default authentication user model."""

    __tablename__ = "auth_users"
    __table_args__ = {"extend_existing": True}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(length=320), unique=True, index=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(length=1024), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_superuser: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    role: Mapped[str] = mapped_column(String(length=50), default=UserRole.USER.value, nullable=False)
    display_name: Mapped[str] = mapped_column(String(length=100), nullable=False)
    avatar_url: Mapped[Optional[str]] = mapped_column(String(length=500), nullable=True, default=None)
    bio: Mapped[Optional[str]] = mapped_column(String(length=1000), nullable=True, default=None)

    def __repr__(self) -> str:
        return (
            f"<User(id={self.id}, email='{self.email}', role='{self.role}', "
            f"display_name='{self.display_name}')>"
        )

    def has_role(self, required_role: str | UserRole) -> bool:
        """Check whether the user satisfies the requested role."""
        if isinstance(required_role, UserRole):
            required_role = required_role.value

        role_hierarchy = {
            UserRole.ADMIN.value: 3,
            UserRole.USER.value: 2,
            UserRole.GUEST.value: 1,
        }

        user_level = role_hierarchy.get(self.role, 0)
        required_level = role_hierarchy.get(required_role, 999)
        return user_level >= required_level
