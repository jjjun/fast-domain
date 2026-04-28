"""FastAPI Users manager configuration."""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import AsyncGenerator, Optional

from fastapi import Depends, Request
from fastapi_users import BaseUserManager, IntegerIDMixin
from fastapi_users_db_sqlalchemy import SQLAlchemyUserDatabase
from fastapi_users.password import PasswordHelper
from passlib.context import CryptContext
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.auth.config import DEFAULT_AUTH_SECRET_KEY
from fast_domain.auth.models import User, UserRole
from repom.database import get_async_db_session

logger = logging.getLogger(__name__)


def normalize_display_name(display_name: str) -> str:
    """Normalize a display name before persistence."""
    normalized = display_name.strip()
    if not normalized:
        raise ValueError("display_name must not be blank")
    return normalized[:100]


def normalize_avatar_url(avatar_url: Optional[str]) -> Optional[str]:
    """Normalize an avatar URL before persistence."""
    if not isinstance(avatar_url, str):
        return None
    stripped = avatar_url.strip()
    return stripped if stripped else None


def normalize_bio(bio: Optional[str]) -> Optional[str]:
    """Normalize a profile bio before persistence."""
    if not isinstance(bio, str):
        return None
    stripped = bio.strip()
    return stripped[:1000] if stripped else None


def normalize_role(role: str) -> str:
    """Normalize a role string before persistence."""
    normalized = role.strip()
    if not normalized:
        raise ValueError("role must not be blank")
    return normalized[:50]


@lru_cache(maxsize=1)
def _get_password_helper_cached(scheme: str) -> PasswordHelper:
    """Return a cached PasswordHelper for the given scheme."""
    pwd_context = CryptContext(schemes=[scheme], deprecated="auto")
    return PasswordHelper(pwd_context)


def get_password_helper() -> PasswordHelper:
    """Return the configured PasswordHelper (cached per scheme)."""
    try:
        from fast_domain.config import config

        scheme = config.auth.password_hash_scheme
    except (ImportError, AttributeError):
        scheme = "argon2"

    return _get_password_helper_cached(scheme)


class UserManager(IntegerIDMixin, BaseUserManager[User, int]):
    """FastAPI Users manager."""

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
        logger.info("User %s (%s) registered with role '%s'", user.id, user.email, user.role)

    async def on_after_forgot_password(
        self, user: User, token: str, request: Optional[Request] = None
    ):
        logger.info("User %s requested password reset", user.id)

    async def on_after_request_verify(
        self, user: User, token: str, request: Optional[Request] = None
    ):
        logger.info("User %s requested email verification", user.id)

    async def create(
        self,
        user_create,
        safe: bool = False,
        request: Optional[Request] = None,
    ) -> User:
        """Create a user while applying fast-domain defaults."""
        if not getattr(user_create, "role", None):
            try:
                from fast_domain.config import config

                user_create.role = config.auth.default_user_role
            except ImportError:
                user_create.role = UserRole.USER.value

        user_create.display_name = normalize_display_name(user_create.display_name)
        if hasattr(user_create, "avatar_url"):
            user_create.avatar_url = normalize_avatar_url(user_create.avatar_url)
        if hasattr(user_create, "bio"):
            user_create.bio = normalize_bio(user_create.bio)

        return await super().create(user_create, safe=safe, request=request)


async def get_user_db(
    session: AsyncSession = Depends(get_async_db_session),
) -> AsyncGenerator[SQLAlchemyUserDatabase, None]:
    """Yield the SQLAlchemy user database."""
    yield SQLAlchemyUserDatabase(session, User)


async def get_user_manager(user_db: SQLAlchemyUserDatabase = Depends(get_user_db)):
    """Yield the configured user manager."""
    try:
        from fast_domain.config import config

        secret = config.auth.get_runtime_secret_key(exec_env=config.exec_env)
    except ImportError:
        secret = DEFAULT_AUTH_SECRET_KEY

    password_helper = get_password_helper()

    yield UserManager(
        user_db,
        reset_password_token_secret=secret,
        verification_token_secret=secret,
        password_helper=password_helper,
    )
