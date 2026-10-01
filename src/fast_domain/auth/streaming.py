"""Stream-safe authentication helpers.

Long-lived responses such as SSE or polling streams should resolve auth before
constructing the streaming response body. These helpers read the same bearer and
cookie tokens as the normal FastAPI Users dependencies, then return detached user
data after the auth database session has been cleaned up.
"""

from __future__ import annotations

import contextlib
import inspect
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException, Request, status

from fast_domain.auth.config import ResolvedAuthMount
from fast_domain.auth.models import UserRole
from fast_domain.auth.normalization import normalize_tenant
from fast_domain.auth.roles import role_satisfies


@dataclass(frozen=True)
class StreamAuthUser:
    """Detached authenticated user data safe to keep during a stream."""

    id: int
    tenant: str
    email: str
    role: str
    is_active: bool
    is_superuser: bool
    is_verified: bool
    display_name: str
    avatar_url: str | None
    bio: str | None

    def has_role(self, required_role: str | UserRole) -> bool:
        """Check whether this detached user satisfies the requested role."""
        if isinstance(required_role, UserRole):
            required_role = required_role.value
        return role_satisfies(self.role, required_role)


def extract_stream_auth_token(request: Request, mount: ResolvedAuthMount) -> str | None:
    """Extract a bearer or cookie token for ``mount``, honoring configured transports."""
    tokens = extract_stream_auth_tokens(request, mount)
    return tokens[0] if tokens else None


def extract_stream_auth_tokens(request: Request, mount: ResolvedAuthMount) -> tuple[str, ...]:
    """Return configured auth tokens in bearer-then-cookie order."""
    from fast_domain.auth._config import load_auth_runtime

    auth_config = load_auth_runtime().auth
    tokens = []

    if auth_config.enable_bearer:
        header = request.headers.get("authorization")
        if header and header.lower().startswith("bearer "):
            bearer_token = header[len("bearer ") :].strip()
            if bearer_token:
                tokens.append(bearer_token)

    if auth_config.enable_cookie:
        cookie_token = request.cookies.get(mount.cookie_name)
        if cookie_token and cookie_token not in tokens:
            tokens.append(cookie_token)

    return tuple(tokens)


def detach_stream_auth_user(user: Any) -> StreamAuthUser:
    """Copy auth fields from an ORM user into a stream-safe value object."""
    role = getattr(user, "role")
    if isinstance(role, UserRole):
        role = role.value

    return StreamAuthUser(
        id=getattr(user, "id"),
        tenant=getattr(user, "tenant"),
        email=getattr(user, "email"),
        role=role,
        is_active=getattr(user, "is_active", False),
        is_superuser=getattr(user, "is_superuser", False),
        is_verified=getattr(user, "is_verified", False),
        display_name=getattr(user, "display_name"),
        avatar_url=getattr(user, "avatar_url", None),
        bio=getattr(user, "bio", None),
    )


@contextlib.asynccontextmanager
async def stream_auth_session_for_request(request: Request) -> AsyncIterator[Any]:
    """Yield an async auth session, preferring app dependency overrides.

    Test applications often override ``repom.database.get_async_db_session`` to
    share a fixture-managed transaction. In that case this helper only closes the
    override generator. For normal runtime sessions it rolls back any read
    transaction and closes the session before auth data is returned to callers.
    """
    from repom.database import get_async_db_session, get_reusable_async_session

    overrides = getattr(request.app, "dependency_overrides", None) or {}
    override = overrides.get(get_async_db_session)

    if override is not None:
        dependency = override()
        session = await _next_dependency_value(dependency)
        try:
            yield session
        finally:
            await _close_dependency(dependency)
    else:
        async with get_reusable_async_session() as session:
            try:
                yield session
            finally:
                if session.in_transaction():
                    await session.rollback()


async def resolve_stream_auth_user_optional(
    request: Request,
    tenant: str | None = None,
) -> StreamAuthUser | None:
    """Resolve the request user for ``tenant``'s mount, returning detached data or ``None``."""
    from fast_domain.auth._config import load_auth_runtime
    from fast_domain.auth.backend import get_jwt_strategy
    from fast_domain.auth.manager import TenantScopedUserDatabase, build_user_manager
    from fast_domain.auth.models import User

    runtime = load_auth_runtime()
    mount = runtime.auth.resolve_mount(tenant)
    tokens = extract_stream_auth_tokens(request, mount)
    if not tokens:
        return None

    strategy = get_jwt_strategy(mount.tenant)

    async with stream_auth_session_for_request(request) as session:
        user_db = TenantScopedUserDatabase(session, User, mount.tenant)
        user_manager = build_user_manager(user_db)
        for token in tokens:
            user = await strategy.read_token(token, user_manager)
            if user is None:
                continue
            detached = detach_stream_auth_user(user)
            if detached.is_active:
                return detached
    return None


async def resolve_stream_auth_user(
    request: Request,
    *,
    required_role: str | UserRole | None = None,
    tenant: str | None = None,
) -> StreamAuthUser:
    """Resolve and authorize a user before starting a streaming response.

    Routes should call this helper before returning ``StreamingResponse``. The
    returned value is detached from SQLAlchemy, so keeping it for the lifetime of
    the stream does not keep an auth database session open.
    """
    user = await resolve_stream_auth_user_optional(request, tenant)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    if tenant is not None and normalize_tenant(user.tenant) != normalize_tenant(tenant):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="TENANT_MISMATCH",
        )

    if required_role is not None and not user.has_role(required_role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Insufficient permissions. Required role: {required_role}",
        )

    return user


async def _next_dependency_value(dependency: Any) -> Any:
    if inspect.isasyncgen(dependency):
        return await anext(dependency)
    if inspect.isgenerator(dependency):
        return next(dependency)
    if inspect.isawaitable(dependency):
        return await dependency
    return dependency


async def _close_dependency(dependency: Any) -> None:
    if inspect.isasyncgen(dependency):
        with contextlib.suppress(Exception):
            await dependency.aclose()
    elif inspect.isgenerator(dependency):
        with contextlib.suppress(Exception):
            dependency.close()
