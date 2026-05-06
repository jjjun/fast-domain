"""Authentication backend configuration."""

from __future__ import annotations

import inspect
import logging
from typing import Any, Callable

from fastapi import Response
from fastapi_users import FastAPIUsers
from fastapi_users.authentication import (
    AuthenticationBackend,
    BearerTransport,
    CookieTransport,
    JWTStrategy,
)

from fast_domain.auth._config import load_auth_config_or_default
from fast_domain.auth.config import DEFAULT_AUTH_SECRET_KEY
from fast_domain.auth.jwt import FastDomainJWTStrategy, is_asymmetric_jwt_algorithm
from fast_domain.auth.manager import get_user_manager
from fast_domain.auth.models import User

logger = logging.getLogger(__name__)

_auth_backends: list[AuthenticationBackend] = []
_fastapi_users: FastAPIUsers[User, int] | None = None
_current_user_dependency: Callable | None = None
_current_active_user_dependency: Callable | None = None
_current_optional_user_dependency: Callable | None = None
_jwt_strategy_cache_key: tuple[Any, ...] | None = None
_jwt_strategy_cache: JWTStrategy | None = None
_dependency_parameter_cache: dict[int, tuple[Callable, frozenset[str]]] = {}


def _sync_dependency_signature(target: Callable, dependency: Callable | None) -> None:
    """Synchronize a stable dependency function with a FastAPI Users dependency."""
    if dependency is not None:
        target.__signature__ = inspect.signature(dependency)
        _get_dependency_parameter_names(dependency)


def _get_dependency_parameter_names(dependency: Callable) -> frozenset[str]:
    """Return accepted dependency parameter names without repeated signature work."""
    cache_key = id(dependency)
    cached = _dependency_parameter_cache.get(cache_key)
    if cached is not None and cached[0] is dependency:
        return cached[1]

    parameter_names = frozenset(inspect.signature(dependency).parameters)
    _dependency_parameter_cache[cache_key] = (dependency, parameter_names)
    return parameter_names


async def _call_dependency(dependency: Callable | None, *args, **kwargs):
    """Call a configured dependency while tolerating stale extra keyword values."""
    if dependency is None:
        raise RuntimeError("Authentication dependency is not configured")

    parameter_names = _get_dependency_parameter_names(dependency)
    accepted_kwargs = {
        name: value
        for name, value in kwargs.items()
        if name in parameter_names
    }
    result = dependency(*args, **accepted_kwargs)
    if inspect.isawaitable(result):
        return await result
    return result


async def current_user(*args: Any, **kwargs: Any):
    """FastAPI dependency returning the current authenticated user."""
    return await _call_dependency(get_current_user_dependency(), *args, **kwargs)


async def current_active_user(*args: Any, **kwargs: Any):
    """FastAPI dependency returning the current active authenticated user."""
    return await _call_dependency(get_current_active_user_dependency(), *args, **kwargs)


async def current_user_optional(*args: Any, **kwargs: Any):
    """FastAPI dependency returning the current active user or None."""
    return await _call_dependency(get_current_optional_user_dependency(), *args, **kwargs)


def get_jwt_strategy() -> JWTStrategy:
    """Return the current JWT strategy."""
    global _jwt_strategy_cache_key
    global _jwt_strategy_cache

    runtime = load_auth_config_or_default()
    auth_config = runtime.auth

    algorithm = auth_config.algorithm
    lifetime_seconds = auth_config.access_token_expire_minutes * 60
    if is_asymmetric_jwt_algorithm(algorithm):
        auth_config.validate_production_safety(exec_env=runtime.exec_env)
        secret = auth_config.private_key or ""
        public_key = auth_config.public_key
    else:
        secret = auth_config.get_runtime_secret_key(exec_env=runtime.exec_env)
        public_key = None
    token_audience = auth_config.access_token_audience
    issuer = auth_config.access_token_issuer
    include_iat = auth_config.access_token_include_iat
    include_role = auth_config.access_token_include_role
    key_id = auth_config.key_id

    audience_key = (
        ("str", token_audience)
        if isinstance(token_audience, str)
        else ("list", tuple(token_audience))
    )
    cache_key = (
        secret,
        public_key,
        algorithm,
        key_id,
        issuer,
        audience_key,
        lifetime_seconds,
        include_iat,
        include_role,
    )
    if _jwt_strategy_cache_key == cache_key and _jwt_strategy_cache is not None:
        return _jwt_strategy_cache

    if secret == DEFAULT_AUTH_SECRET_KEY:
        logger.warning(
            "Using default secret key for JWT. Please set config.auth.secret_key in production!"
        )

    strategy = FastDomainJWTStrategy(
        secret=secret,
        lifetime_seconds=lifetime_seconds,
        token_audience=token_audience,
        algorithm=algorithm,
        public_key=public_key,
        issuer=issuer,
        include_iat=include_iat,
        include_role=include_role,
        key_id=key_id,
    )
    _jwt_strategy_cache_key = cache_key
    _jwt_strategy_cache = strategy
    return strategy


def get_bearer_transport() -> BearerTransport:
    """Return the current bearer transport."""
    runtime = load_auth_config_or_default()
    return BearerTransport(tokenUrl=runtime.auth.token_url)


def get_cookie_transport() -> CookieTransport:
    """Return the current cookie transport."""
    runtime = load_auth_config_or_default()
    auth_config = runtime.auth
    return CookieTransport(
        cookie_name=auth_config.cookie_name,
        cookie_max_age=auth_config.access_token_expire_minutes * 60,
        cookie_secure=auth_config.cookie_secure,
        cookie_httponly=auth_config.cookie_httponly,
        cookie_samesite=auth_config.cookie_samesite,
    )


def apply_login_cookie(response: Response, token: str) -> None:
    """Set the auth cookie on a login response when cookie auth is enabled."""
    runtime = load_auth_config_or_default()
    auth_config = runtime.auth
    if not auth_config.enable_cookie:
        return

    response.set_cookie(
        key=auth_config.cookie_name,
        value=token,
        max_age=auth_config.access_token_expire_minutes * 60,
        httponly=auth_config.cookie_httponly,
        secure=auth_config.cookie_secure,
        samesite=auth_config.cookie_samesite,
    )


def clear_auth_cookie(response: Response) -> None:
    """Clear the auth cookie on a logout response when cookie auth is enabled."""
    runtime = load_auth_config_or_default()
    auth_config = runtime.auth
    if not auth_config.enable_cookie:
        return

    response.delete_cookie(
        key=auth_config.cookie_name,
        httponly=auth_config.cookie_httponly,
        secure=auth_config.cookie_secure,
        samesite=auth_config.cookie_samesite,
    )


def get_auth_backends() -> list[AuthenticationBackend]:
    """Build authentication backends from current config."""
    backends: list[AuthenticationBackend] = []

    runtime = load_auth_config_or_default()
    auth_config = runtime.auth
    auth_config.validate_production_safety(exec_env=runtime.exec_env)
    if (
        auth_config.login_rate_limit_enabled
        and auth_config.login_rate_limit_store.strip().lower() == "memory"
        and auth_config.is_production_env(runtime.exec_env)
    ):
        logger.warning(
            "config.auth.login_rate_limit_store='memory' is process-local; "
            "use 'redis' for production login rate limiting."
        )
    enable_bearer = auth_config.enable_bearer
    enable_cookie = auth_config.enable_cookie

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
    global _current_optional_user_dependency

    _auth_backends = get_auth_backends()
    _fastapi_users = FastAPIUsers[User, int](get_user_manager, _auth_backends)
    _current_user_dependency = _fastapi_users.current_user()
    _current_active_user_dependency = _fastapi_users.current_user(active=True)
    _current_optional_user_dependency = _fastapi_users.current_user(optional=True, active=True)

    _sync_dependency_signature(current_user, _current_user_dependency)
    _sync_dependency_signature(current_active_user, _current_active_user_dependency)
    _sync_dependency_signature(current_user_optional, _current_optional_user_dependency)

    return _fastapi_users


def get_fastapi_users() -> FastAPIUsers[User, int]:
    """Return the configured FastAPI Users instance."""
    return _fastapi_users or configure_auth()


def get_current_user_dependency() -> Callable:
    return _current_user_dependency or configure_auth().current_user()


def get_current_active_user_dependency() -> Callable:
    return _current_active_user_dependency or configure_auth().current_user(active=True)


def get_current_optional_user_dependency() -> Callable:
    return _current_optional_user_dependency or configure_auth().current_user(optional=True, active=True)
