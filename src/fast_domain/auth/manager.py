"""FastAPI Users manager configuration."""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import AsyncGenerator, Optional

from fastapi import Depends, Request
from fastapi_users import BaseUserManager, IntegerIDMixin
from fastapi_users_db_sqlalchemy import SQLAlchemyUserDatabase
from fastapi_users.password import PasswordHelper
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from pwdlib.hashers.bcrypt import BcryptHasher
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.auth._config import load_auth_config_or_default
from fast_domain.auth.config import DEFAULT_AUTH_SECRET_KEY
from fast_domain.auth.models import User, UserRole
from fast_domain.auth.normalization import (
    normalize_avatar_url,
    normalize_bio,
    normalize_display_name,
    normalize_role,
)
from repom.database import get_async_db_session

logger = logging.getLogger(__name__)


def build_password_helper_for_scheme(scheme: str) -> PasswordHelper:
    """Build a PasswordHelper that hashes with the configured scheme.

    Both configured modes keep verification support for Argon2 and Bcrypt so
    existing hashes remain usable while new hashes follow the selected scheme.
    """
    normalized_scheme = scheme.strip().lower()
    if normalized_scheme == "argon2":
        hashers = (Argon2Hasher(), BcryptHasher())
    elif normalized_scheme == "bcrypt":
        hashers = (BcryptHasher(), Argon2Hasher())
    else:
        raise ValueError("password_hash_scheme must be one of: argon2, bcrypt")

    return PasswordHelper(PasswordHash(hashers))


@lru_cache(maxsize=1)
def _get_password_helper_cached(scheme: str) -> PasswordHelper:
    """Return a cached PasswordHelper for the given scheme."""
    return build_password_helper_for_scheme(scheme)



def get_password_helper() -> PasswordHelper:
    """Return the configured PasswordHelper (cached per scheme)."""
    runtime = load_auth_config_or_default()
    scheme = runtime.auth.password_hash_scheme

    return _get_password_helper_cached(scheme)


def requires_admin_password_guard(role: str, default_admin_role: str | None) -> bool:
    """Return whether creating this role should reject default admin passwords."""
    normalized_role = normalize_role(role)
    normalized_default_admin_role = (
        normalize_role(default_admin_role)
        if default_admin_role
        else UserRole.ADMIN.value
    )
    if normalized_role == normalized_default_admin_role:
        return True

    probe_user = User(
        email="role-check@example.invalid",
        hashed_password="unused",
        role=normalized_role,
        display_name="Role Check",
    )
    return probe_user.has_role(UserRole.ADMIN)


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
        runtime = load_auth_config_or_default()
        auth_config = runtime.auth

        if not getattr(user_create, "role", None):
            user_create.role = auth_config.default_user_role or UserRole.USER.value

        user_create.role = normalize_role(user_create.role)
        if requires_admin_password_guard(
            user_create.role,
            auth_config.default_admin_role,
        ):
            auth_config.validate_admin_password_for_environment(
                password=user_create.password,
                exec_env=runtime.exec_env,
            )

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
    runtime = load_auth_config_or_default()
    secret = runtime.auth.get_runtime_secret_key(exec_env=runtime.exec_env)
    if not secret:
        secret = DEFAULT_AUTH_SECRET_KEY

    password_helper = get_password_helper()

    yield UserManager(
        user_db,
        reset_password_token_secret=secret,
        verification_token_secret=secret,
        password_helper=password_helper,
    )
