"""FastAPI Users manager configuration."""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any, AsyncGenerator, Optional

from fastapi import Depends, Request
from fastapi_users import BaseUserManager, IntegerIDMixin
from fastapi_users.password import PasswordHelper
from fastapi_users_db_sqlalchemy import SQLAlchemyUserDatabase
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError
from pwdlib.hashers.argon2 import Argon2Hasher
from repom.database import get_async_db_session
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.auth._config import load_auth_config_or_default
from fast_domain.auth.models import User, UserRole
from fast_domain.auth.normalization import (
    is_admin_equivalent_role,
    normalize_avatar_url,
    normalize_bio,
    normalize_display_name,
    normalize_email,
    normalize_role,
    normalize_tenant,
)

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _get_password_helper_cached() -> PasswordHelper:
    """Return the cached Argon2id password helper.

    The parameters use 3 iterations, 64 MiB of memory, 4 parallel threads,
    a 32-byte hash, and a 16-byte random salt.
    """
    hasher = Argon2Hasher(
        time_cost=3,
        memory_cost=65536,
        parallelism=4,
        hash_len=32,
        salt_len=16,
    )
    return PasswordHelper(PasswordHash((hasher,)))



def get_password_helper() -> PasswordHelper:
    """Return the cached Argon2id password helper."""
    return _get_password_helper_cached()


def requires_admin_password_guard(role: str, default_admin_role: str | None) -> bool:
    """Return whether creating this role should reject default admin passwords."""
    return is_admin_equivalent_role(role, default_admin_role)


class TenantScopedUserDatabase(SQLAlchemyUserDatabase):
    """SQLAlchemy user database scoped to a single tenant."""

    def __init__(
        self,
        session: AsyncSession,
        user_table: type[User],
        tenant: str,
    ):
        super().__init__(session, user_table)
        self.tenant = tenant

    async def get(self, id: int) -> Optional[User]:
        statement = select(self.user_table).where(
            self.user_table.id == id,
            self.user_table.tenant == self.tenant,
        )
        return await self._get_user(statement)

    async def get_by_email(self, email: str) -> Optional[User]:
        statement = select(self.user_table).where(
            self.user_table.email == normalize_email(email),
            self.user_table.tenant == self.tenant,
        )
        return await self._get_user(statement)

    async def get_by_oauth_account(self, oauth: str, account_id: str) -> Optional[User]:
        if self.oauth_account_table is None:
            raise NotImplementedError()

        statement = (
            select(self.user_table)
            .join(self.oauth_account_table)
            .where(self.oauth_account_table.oauth_name == oauth)  # type: ignore
            .where(self.oauth_account_table.account_id == account_id)  # type: ignore
            .where(self.user_table.tenant == self.tenant)
        )
        return await self._get_user(statement)

    async def create(self, create_dict: dict[str, Any]) -> User:
        create_dict.setdefault("tenant", self.tenant)
        return await super().create(create_dict)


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

    async def authenticate(self, credentials):
        """Authenticate credentials without accepting unsupported hash formats."""
        try:
            return await super().authenticate(credentials)
        except UnknownHashError:
            return None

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

        user_create.email = normalize_email(user_create.email)

        if not getattr(user_create, "role", None):
            user_create.role = auth_config.default_user_role or UserRole.USER.value

        user_create.role = normalize_role(user_create.role)

        if hasattr(user_create, "tenant"):
            if not getattr(user_create, "tenant", None):
                user_create.tenant = auth_config.tenant
            user_create.tenant = normalize_tenant(user_create.tenant)
            resolved_tenant = user_create.tenant
        else:
            resolved_tenant = normalize_tenant(self.user_db.tenant)

        if is_admin_equivalent_role(
            user_create.role, auth_config.default_admin_role
        ) and resolved_tenant != normalize_tenant(auth_config.tenant):
            raise ValueError("ADMIN_ROLE_REQUIRES_DEFAULT_TENANT")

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
) -> AsyncGenerator[TenantScopedUserDatabase, None]:
    """Yield the SQLAlchemy user database scoped to the default tenant."""
    runtime = load_auth_config_or_default()
    yield TenantScopedUserDatabase(session, User, normalize_tenant(runtime.auth.tenant))


async def get_user_manager(user_db: TenantScopedUserDatabase = Depends(get_user_db)):
    """Yield the configured user manager for the default tenant."""
    runtime = load_auth_config_or_default()
    secret = runtime.auth.get_runtime_secret_key(exec_env=runtime.exec_env)

    password_helper = get_password_helper()

    yield UserManager(
        user_db,
        reset_password_token_secret=secret,
        verification_token_secret=secret,
        password_helper=password_helper,
    )


def get_user_db_for(tenant: str):
    """Return a FastAPI dependency yielding a user database scoped to ``tenant``."""
    normalized_tenant = normalize_tenant(tenant)

    async def _get_user_db(
        session: AsyncSession = Depends(get_async_db_session),
    ) -> TenantScopedUserDatabase:
        return TenantScopedUserDatabase(session, User, normalized_tenant)

    return _get_user_db


def get_user_manager_for(tenant: str):
    """Return a FastAPI dependency yielding a user manager scoped to ``tenant``."""
    user_db_dependency = get_user_db_for(tenant)

    async def _get_user_manager(
        session: AsyncSession = Depends(get_async_db_session),
    ) -> UserManager:
        user_db = await user_db_dependency(session=session)
        runtime = load_auth_config_or_default()
        secret = runtime.auth.get_runtime_secret_key(exec_env=runtime.exec_env)

        return UserManager(
            user_db,
            reset_password_token_secret=secret,
            verification_token_secret=secret,
            password_helper=get_password_helper(),
        )

    return _get_user_manager
