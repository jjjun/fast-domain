from __future__ import annotations

import inspect
import logging
from functools import wraps
from typing import Any, Callable, Dict

from fast_domain.dependencies import (
    async_find_and_serialize,
    create_repository_instance,
    find_and_serialize,
)
from repom.database import _db_manager

from .base import _call_with_optional_result, _call_with_optional_result_async

__all__ = ["list_endpoint"]


def _apply_default_order_by_sync(
    repository_class: type,
    default_order_by: str | None,
    order_params: Dict[str, Any],
    session: Any | None,
) -> None:
    """Apply default order_by when missing (sync)."""
    if not default_order_by or order_params.get("order_by"):
        return

    repo = create_repository_instance(repository_class, session)
    try:
        order_params["order_by"] = repo.parse_order_by(repo.model, default_order_by)
    except ValueError as exc:
        logging.warning(
            "Invalid default_order_by '%s' for %s: %s",
            default_order_by,
            repository_class.__name__,
            exc,
        )


async def _apply_default_order_by_async(
    repository_class: type,
    default_order_by: str | None,
    order_params: Dict[str, Any],
    session: Any | None,
) -> None:
    """Apply default order_by when missing (async)."""
    if not default_order_by or order_params.get("order_by"):
        return

    repo = create_repository_instance(repository_class, session)
    try:
        order_params["order_by"] = repo.parse_order_by(repo.model, default_order_by)
    except ValueError as exc:
        logging.warning(
            "Invalid default_order_by '%s' for %s: %s",
            default_order_by,
            repository_class.__name__,
            exc,
        )


def list_endpoint(
    repository_class: type,
    query_modifier: Callable[[Dict[str, Any], Any], None] | None = None,
    include_count: bool = False,
    default_order_by: str | None = None,
):
    """List retrieval endpoint decorator with automatic pagination, filtering, and sorting."""

    def decorator(func: Callable):
        if inspect.iscoroutinefunction(func):

            @wraps(func)
            async def async_wrapper(*args, **kwargs):
                pagination = kwargs.get("pagination")
                order_params = kwargs.get("order_params")
                filter_params = kwargs.get("filter_params")
                session = kwargs.get("session")

                if default_order_by and not order_params.get("order_by"):
                    if session is not None:
                        await _apply_default_order_by_async(
                            repository_class, default_order_by, order_params, session
                        )
                    else:
                        async with _db_manager.get_async_session() as session_ctx:
                            await _apply_default_order_by_async(
                                repository_class, default_order_by, order_params, session_ctx
                            )

                result = await async_find_and_serialize(
                    repository_class,
                    filter_params,
                    pagination,
                    order_params,
                    record_modifier=None,
                    query_modifier=query_modifier,
                    include_count=include_count,
                    session=session,
                )

                sig = inspect.signature(func)
                return await _call_with_optional_result_async(
                    func, sig, "_list_result", result, args, kwargs, remove_model=False
                )

            return async_wrapper

        @wraps(func)
        def sync_wrapper(*args, **kwargs):
            pagination = kwargs.get("pagination")
            order_params = kwargs.get("order_params")
            filter_params = kwargs.get("filter_params")
            session = kwargs.get("session")

            if default_order_by and not order_params.get("order_by"):
                if session is not None:
                    _apply_default_order_by_sync(
                        repository_class, default_order_by, order_params, session
                    )
                else:
                    with _db_manager.get_sync_session() as session_ctx:
                        _apply_default_order_by_sync(
                            repository_class, default_order_by, order_params, session_ctx
                        )

            result = find_and_serialize(
                repository_class,
                filter_params,
                pagination,
                order_params,
                record_modifier=None,
                query_modifier=query_modifier,
                include_count=include_count,
                session=session,
            )

            sig = inspect.signature(func)
            return _call_with_optional_result(
                func, sig, "_list_result", result, args, kwargs, remove_model=False
            )

        return sync_wrapper

    return decorator
