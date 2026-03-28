"""Authentication backend configuration."""

from __future__ import annotations

import inspect
import logging
from typing import Callable

from fastapi_users import FastAPIUsers
from fastapi_users.authentication import (
    AuthenticationBackend,
    BearerTransport,
    CookieTransport,
    JWTStrategy,
)

from fast_domain.auth.manager import get_user_manager
from fast_domain.auth.models import User

logger = logging.getLogger(__name__)

_auth_backends: list[AuthenticationBackend] = []
_fastapi_users: FastAPIUsers[User, int] | None = None
_current_user_dependency: Callable | None = None
_current_active_user_dependency: Callable | None = None
_current_verified_user_dependency: Callable | None = None
_current_superuser_dependency: Callable | None = None
_current_optional_user_dependency: Callable | None = None


class DynamicDependency:
    """Proxy object whose callable signature can be refreshed."""

    def __init__(self, getter: Callable[[], Callable | None]):
        self._getter = getter

    def refresh(self) -> None:
        dependency = self._getter()
        if dependency is not None:
            self.__signature__ = inspect.signature(dependency)

    async def __call__(self, *args, **kwargs):
        dependency = self._getter()
        if dependency is None:
            raise RuntimeError("Authentication dependency is not configured")

        result = dependency(*args, **kwargs)
        if inspect.isawaitable(result):
            return await result
        return result


def get_jwt_strategy() -> JWTStrategy:
    """Return the current JWT strategy."""
    try:
        from fast_domain.config import config

        secret = config.auth.secret_key or "CHANGE_THIS_SECRET_KEY"
        algorithm = config.auth.algorithm
        lifetime_seconds = config.auth.access_token_expire_minutes * 60
    except ImportError:
        secret = "CHANGE_THIS_SECRET_KEY"
        algorithm = "HS256"
        lifetime_seconds = 30 * 60

    if secret == "CHANGE_THIS_SECRET_KEY":
        logger.warning(
            "Using default secret key for JWT. Please set config.auth.secret_key in production!"
        )

    return JWTStrategy(secret=secret, lifetime_seconds=lifetime_seconds, algorithm=algorithm)


def get_bearer_transport() -> BearerTransport:
    """Return the current bearer transport."""
    try:
        from fast_domain.config import config

        token_url = config.auth.token_url
    except ImportError:
        token_url = "auth/login"

    return BearerTransport(tokenUrl=token_url)


def get_cookie_transport() -> CookieTransport:
    """Return the current cookie transport."""
    try:
        from fast_domain.config import config

        return CookieTransport(
            cookie_name=config.auth.cookie_name,
            cookie_max_age=config.auth.access_token_expire_minutes * 60,
            cookie_secure=config.auth.cookie_secure,
            cookie_httponly=config.auth.cookie_httponly,
            cookie_samesite=config.auth.cookie_samesite,
        )
    except ImportError:
        logger.warning("Config not available, using default cookie settings")
        return CookieTransport(
            cookie_name="access_token",
            cookie_max_age=30 * 60,
            cookie_secure=False,
            cookie_httponly=True,
            cookie_samesite="lax",
        )


def get_auth_backends() -> list[AuthenticationBackend]:
    """Build authentication backends from current config."""
    backends: list[AuthenticationBackend] = []

    try:
        from fast_domain.config import config

        enable_bearer = config.auth.enable_bearer
        enable_cookie = config.auth.enable_cookie
    except (ImportError, AttributeError):
        enable_bearer = True
        enable_cookie = False

    if enable_bearer:
        backends.append(
            AuthenticationBackend(
                name="jwt-bearer",
                transport=get_bearer_transport(),
                get_strategy=get_jwt_strategy,
            )
        )

    if enable_cookie:
        backends.append(
            AuthenticationBackend(
                name="jwt-cookie",
                transport=get_cookie_transport(),
                get_strategy=get_jwt_strategy,
            )
        )

    if not backends:
        logger.warning("No authentication backends enabled; falling back to bearer")
        backends.append(
            AuthenticationBackend(
                name="jwt-bearer",
                transport=get_bearer_transport(),
                get_strategy=get_jwt_strategy,
            )
        )

    return backends


def configure_auth() -> FastAPIUsers[User, int]:
    """Rebuild auth backends and dependency callables from current config."""
    global _auth_backends
    global _fastapi_users
    global _current_user_dependency
    global _current_active_user_dependency
    global _current_verified_user_dependency
    global _current_superuser_dependency
    global _current_optional_user_dependency

    _auth_backends = get_auth_backends()
    _fastapi_users = FastAPIUsers[User, int](get_user_manager, _auth_backends)
    _current_user_dependency = _fastapi_users.current_user()
    _current_active_user_dependency = _fastapi_users.current_user(active=True)
    _current_verified_user_dependency = _fastapi_users.current_user(active=True, verified=True)
    _current_superuser_dependency = _fastapi_users.current_user(active=True, superuser=True)
    _current_optional_user_dependency = _fastapi_users.current_user(optional=True)

    current_user.refresh()
    current_active_user.refresh()
    current_verified_user.refresh()
    current_superuser.refresh()
    current_user_optional.refresh()

    return _fastapi_users


def get_fastapi_users() -> FastAPIUsers[User, int]:
    """Return the configured FastAPI Users instance."""
    return _fastapi_users or configure_auth()


def get_current_user_dependency() -> Callable:
    return _current_user_dependency or configure_auth().current_user()


def get_current_active_user_dependency() -> Callable:
    return _current_active_user_dependency or configure_auth().current_user(active=True)


def get_current_verified_user_dependency() -> Callable:
    return _current_verified_user_dependency or configure_auth().current_user(active=True, verified=True)


def get_current_superuser_dependency() -> Callable:
    return _current_superuser_dependency or configure_auth().current_user(active=True, superuser=True)


def get_current_optional_user_dependency() -> Callable:
    return _current_optional_user_dependency or configure_auth().current_user(optional=True)


current_user = DynamicDependency(get_current_user_dependency)
current_active_user = DynamicDependency(get_current_active_user_dependency)
current_verified_user = DynamicDependency(get_current_verified_user_dependency)
current_superuser = DynamicDependency(get_current_superuser_dependency)
current_user_optional = DynamicDependency(get_current_optional_user_dependency)

configure_auth()
