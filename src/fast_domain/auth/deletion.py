"""User deletion hooks and transactional deletion service."""

from __future__ import annotations

import inspect
import logging
from collections.abc import Awaitable, Callable, Sequence
from importlib import import_module

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from fast_domain.auth.models import User

logger = logging.getLogger(__name__)

UserDeletionHook = (
    Callable[[Session, User], None]
    | Callable[[AsyncSession, User], Awaitable[None]]
)


class UserDeletionVetoed(Exception):
    """Raised by a deletion hook when the account must not be deleted."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


_user_deletion_hooks: list[UserDeletionHook] = []
_configured_user_deletion_hooks: list[UserDeletionHook] = []
_configured_hook_paths: tuple[str, ...] | None = None


def register_user_deletion_hook(hook: UserDeletionHook) -> None:
    """Register a synchronous or asynchronous hook for auth user deletion."""
    if not callable(hook):
        raise TypeError("User deletion hooks must be callable")
    _user_deletion_hooks.append(hook)


def _resolve_user_deletion_hook(path: str) -> UserDeletionHook:
    module_path, separator, function_name = path.partition(":")
    if not separator or not module_path or not function_name:
        raise ValueError(
            f"Invalid user deletion hook path {path!r}; expected 'module:function'"
        )

    module = import_module(module_path)
    hook = getattr(module, function_name, None)
    if not callable(hook):
        raise TypeError(f"Configured user deletion hook {path!r} is not callable")
    return hook


def load_user_deletion_hooks(paths: Sequence[str]) -> None:
    """Resolve configured ``module:function`` hooks during auth router setup."""
    global _configured_hook_paths
    global _configured_user_deletion_hooks

    hook_paths = tuple(paths)
    if hook_paths == _configured_hook_paths:
        for hook in _configured_user_deletion_hooks:
            if not any(registered is hook for registered in _user_deletion_hooks):
                _user_deletion_hooks.append(hook)
        return

    resolved_hooks = [_resolve_user_deletion_hook(path) for path in hook_paths]
    for configured_hook in _configured_user_deletion_hooks:
        for index, registered_hook in enumerate(_user_deletion_hooks):
            if registered_hook is configured_hook:
                del _user_deletion_hooks[index]
                break

    _configured_hook_paths = hook_paths
    _configured_user_deletion_hooks = resolved_hooks
    _user_deletion_hooks.extend(resolved_hooks)


def _is_async_hook(hook: UserDeletionHook) -> bool:
    return inspect.iscoroutinefunction(hook) or inspect.iscoroutinefunction(
        type(hook).__call__
    )


async def delete_user(
    session: AsyncSession,
    user: User,
    *,
    actor_id: int,
) -> None:
    """Run deletion hooks and delete ``user`` in one database transaction."""
    user_id = user.id
    tenant = user.tenant

    async with session.begin_nested():
        for hook in tuple(_user_deletion_hooks):
            if _is_async_hook(hook):
                await hook(session, user)
            else:
                await session.run_sync(hook, user)

        await session.delete(user)
        await session.flush()

    try:
        await session.commit()
    except BaseException:
        await session.rollback()
        raise

    logger.info(
        "Deleted auth user user_id=%s tenant=%s actor_id=%s",
        user_id,
        tenant,
        actor_id,
    )


__all__ = [
    "UserDeletionHook",
    "UserDeletionVetoed",
    "delete_user",
    "load_user_deletion_hooks",
    "register_user_deletion_hook",
]
