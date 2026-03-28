"""Authentication decorators for RBAC."""

from __future__ import annotations

import inspect
from functools import wraps
from typing import Any, Callable, TypeVar

from fastapi import Depends

from fast_domain.auth.dependencies import (
    get_current_active_user,
    get_current_user_with_role,
)
from fast_domain.auth.models import User, UserRole
from fast_domain.config import config

F = TypeVar("F", bound=Callable[..., Any])


def _build_auth_signature(
    func: Callable[..., Any],
    dependency: Callable[..., User],
) -> tuple[inspect.Signature, str, bool]:
    """Create a FastAPI-aware signature for auth decorators."""
    sig = inspect.signature(func)
    params = list(sig.parameters.values())

    if "current_user" in sig.parameters:
        updated_params = []
        for param in params:
            if param.name == "current_user":
                updated_params.append(
                    param.replace(default=Depends(dependency), annotation=User)
                )
            else:
                updated_params.append(param)
        return sig.replace(parameters=updated_params), "current_user", True

    hidden_name = "_auth_current_user"
    hidden_param = inspect.Parameter(
        hidden_name,
        kind=inspect.Parameter.KEYWORD_ONLY,
        default=Depends(dependency),
        annotation=User,
    )
    return sig.replace(parameters=[*params, hidden_param]), hidden_name, False


def _decorate_with_dependency(func: F, dependency: Callable[..., User]) -> F:
    """Attach a FastAPI dependency while keeping decorator-style usage."""
    signature, injected_name, exposes_current_user = _build_auth_signature(func, dependency)

    if inspect.iscoroutinefunction(func):

        @wraps(func)
        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            if not exposes_current_user:
                kwargs.pop(injected_name, None)
            return await func(*args, **kwargs)

        async_wrapper.__signature__ = signature
        return async_wrapper  # type: ignore[return-value]

    @wraps(func)
    def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
        if not exposes_current_user:
            kwargs.pop(injected_name, None)
        return func(*args, **kwargs)

    sync_wrapper.__signature__ = signature
    return sync_wrapper  # type: ignore[return-value]


def require_role(required_role: str | UserRole) -> Callable[[F], F]:
    """Require the given role for endpoint access."""

    def decorator(func: F) -> F:
        if not config.auth.enable:
            return func

        dependency = get_current_user_with_role(required_role)
        return _decorate_with_dependency(func, dependency)

    return decorator


def require_auth() -> Callable[[F], F]:
    """Require an authenticated user for endpoint access."""

    def decorator(func: F) -> F:
        if not config.auth.enable:
            return func

        return _decorate_with_dependency(func, get_current_active_user)

    return decorator


def inject_current_user_dependency(
    func: Callable[..., Any],
    dependency: Callable[..., User],
) -> Callable[..., Any]:
    """Attach a user dependency to an endpoint function."""
    return _decorate_with_dependency(func, dependency)
