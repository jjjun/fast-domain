"""FastAPI Users manager configuration."""

from __future__ import annotations

import asyncio
import logging
import weakref
from functools import lru_cache
from typing import Any, AsyncGenerator, Optional

from fastapi import Depends, Request
from fastapi_users import BaseUserManager, IntegerIDMixin, exceptions
from fastapi_users.password import PasswordHelper
from fastapi_users_db_sqlalchemy import SQLAlchemyUserDatabase
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError
from pwdlib.hashers.argon2 import Argon2Hasher
from repom.database import get_async_db_session
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.auth._config import load_auth_runtime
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


# Argon2id uses 64 MiB per call, so the hashes in flight are capped per event
# loop. Requests beyond the cap wait on the semaphore without blocking the loop.
PASSWORD_HASH_CONCURRENCY = 4

_password_hash_semaphores: weakref.WeakKeyDictionary[
    asyncio.AbstractEventLoop, asyncio.Semaphore
] = weakref.WeakKeyDictionary()


def _get_password_hash_semaphore() -> asyncio.Semaphore:
    """Return the hashing semaphore of the running event loop, creating it lazily."""
    loop = asyncio.get_running_loop()
    semaphore = _password_hash_semaphores.get(loop)
    if semaphore is None:
        semaphore = asyncio.Semaphore(PASSWORD_HASH_CONCURRENCY)
        _password_hash_semaphores[loop] = semaphore
    return semaphore


async def hash_password_async(
    password: str,
    password_helper: PasswordHelper | None = None,
) -> str:
    """Hash ``password`` in a worker thread so the event loop keeps serving requests."""
    helper = password_helper or get_password_helper()
    async with _get_password_hash_semaphore():
        return await asyncio.to_thread(helper.hash, password)


async def verify_and_update_password_async(
    password: str,
    hashed_password: str,
    password_helper: PasswordHelper | None = None,
) -> tuple[bool, str | None]:
    """Run ``PasswordHelper.verify_and_update`` in a worker thread."""
    helper = password_helper or get_password_helper()
    async with _get_password_hash_semaphore():
        return await asyncio.to_thread(helper.verify_and_update, password, hashed_password)


def requires_admin_password_guard(role: str, default_admin_role: str | None) -> bool:
    """Return whether creating this role should reject default admin passwords."""
    return is_admin_equivalent_role(role, default_admin_role)


def validate_password_for_role(
    password: str,
    role: str,
    auth_config: Any,
    exec_env: str | None,
) -> None:
    """Apply the password policy shared by user creation and password resets."""
    if not password or len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")

    if requires_admin_password_guard(role, auth_config.default_admin_role):
        auth_config.validate_admin_password_for_environment(
            password=password,
            exec_env=exec_env,
        )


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

    async def create(self, create_dict: dict[str, Any]) -> User:
        if create_dict.get("tenant", self.tenant) != self.tenant:
            raise ValueError("CREATE_TENANT_MISMATCH")
        create_dict.setdefault("tenant", self.tenant)
        return await super().create(create_dict)


class UserManager(IntegerIDMixin, BaseUserManager[User, int]):
    """FastAPI Users manager."""

    # Required by BaseUserManager even though fast-domain mounts no
    # reset-password or verification routes.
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
        """Authenticate credentials without accepting unsupported hash formats.

        Mirrors ``BaseUserManager.authenticate`` but runs the Argon2id work off
        the event loop through ``hash_password_async`` and
        ``verify_and_update_password_async``.
        """
        try:
            try:
                user = await self.get_by_email(credentials.username)
            except exceptions.UserNotExists:
                # Hash anyway to mitigate timing attacks, as fastapi-users does.
                await hash_password_async(credentials.password, self.password_helper)
                return None

            verified, updated_password_hash = await verify_and_update_password_async(
                credentials.password, user.hashed_password, self.password_helper
            )
            if not verified:
                return None
            if updated_password_hash is not None:
                await self.user_db.update(user, {"hashed_password": updated_password_hash})
            return user
        except UnknownHashError:
            return None

    async def on_after_register(self, user: User, request: Optional[Request] = None):
        logger.info("User %s (%s) registered with role '%s'", user.id, user.email, user.role)

    async def create(
        self,
        user_create,
        safe: bool = False,
        request: Optional[Request] = None,
    ) -> User:
        """Create a user while applying fast-domain defaults."""
        runtime = load_auth_runtime()
        auth_config = runtime.auth

        user_create.email = normalize_email(user_create.email)

        if not getattr(user_create, "role", None):
            user_create.role = auth_config.default_user_role or UserRole.USER.value

        user_create.role = normalize_role(user_create.role)

        # Resolve the tenant from the binding (the user_db this manager was built
        # for), not from the schema: a caller-supplied tenant that disagrees with
        # the binding must be rejected rather than silently accepted, or the #370
        # admin guard below would compare the caller's tenant against itself.
        bound_tenant = normalize_tenant(getattr(self.user_db, "tenant", auth_config.tenant))

        if hasattr(user_create, "tenant"):
            if not getattr(user_create, "tenant", None):
                user_create.tenant = bound_tenant
            user_create.tenant = normalize_tenant(user_create.tenant)
            if user_create.tenant != bound_tenant:
                raise ValueError("CREATE_TENANT_MISMATCH")

        if is_admin_equivalent_role(
            user_create.role, auth_config.default_admin_role
        ) and bound_tenant != normalize_tenant(auth_config.tenant):
            raise ValueError("ADMIN_ROLE_REQUIRES_DEFAULT_TENANT")

        validate_password_for_role(
            user_create.password,
            user_create.role,
            auth_config,
            runtime.exec_env,
        )

        user_create.display_name = normalize_display_name(user_create.display_name)
        if hasattr(user_create, "avatar_url"):
            user_create.avatar_url = normalize_avatar_url(user_create.avatar_url)
        if hasattr(user_create, "bio"):
            user_create.bio = normalize_bio(user_create.bio)

        return await self._create_hashing_off_loop(user_create, safe, request)

    async def _create_hashing_off_loop(
        self,
        user_create,
        safe: bool,
        request: Optional[Request],
    ) -> User:
        """Create the user with the Argon2id hash computed off the event loop.

        ``BaseUserManager.create`` hashes ``user_create.password`` synchronously and
        has no hook for the hash, so this mirrors it and hashes through
        ``hash_password_async`` instead. The duplicate-email check still runs
        before the hash, as in fastapi-users.
        """
        await self.validate_password(user_create.password, user_create)

        existing_user = await self.user_db.get_by_email(user_create.email)
        if existing_user is not None:
            raise exceptions.UserAlreadyExists()

        user_dict = (
            user_create.create_update_dict()
            if safe
            else user_create.create_update_dict_superuser()
        )
        password = user_dict.pop("password")
        user_dict["hashed_password"] = await hash_password_async(password, self.password_helper)

        created_user = await self.user_db.create(user_dict)

        await self.on_after_register(created_user, request)

        return created_user


def build_user_manager(user_db: TenantScopedUserDatabase) -> UserManager:
    """Build a ``UserManager`` bound to ``user_db``, reading the runtime secret and password helper."""
    runtime = load_auth_runtime()
    secret = runtime.auth.get_runtime_secret_key(exec_env=runtime.exec_env)

    return UserManager(
        user_db,
        reset_password_token_secret=secret,
        verification_token_secret=secret,
        password_helper=get_password_helper(),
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
        return build_user_manager(user_db)

    return _get_user_manager


async def get_user_db(
    session: AsyncSession = Depends(get_async_db_session),
) -> AsyncGenerator[TenantScopedUserDatabase, None]:
    """Yield the SQLAlchemy user database scoped to the default tenant."""
    runtime = load_auth_runtime()
    default_user_db = get_user_db_for(runtime.auth.tenant)
    yield await default_user_db(session=session)


async def get_user_manager(user_db: TenantScopedUserDatabase = Depends(get_user_db)):
    """Yield the configured user manager for the default tenant.

    Kept as its own dependency (rather than delegating to
    ``get_user_manager_for``) so that overriding ``get_user_db`` -- as the
    test client does -- still reaches this dependency through the normal
    FastAPI dependency-override chain.
    """
    yield build_user_manager(user_db)
