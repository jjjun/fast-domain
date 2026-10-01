from __future__ import annotations

import inspect
from typing import Any, Callable, Dict

from fast_domain.dependencies import (
    async_find_and_serialize,
    find_and_serialize,
)

from .base import (
    _call_with_optional_result,
    _call_with_optional_result_async,
    _decorate_endpoint,
)

__all__ = ["list_endpoint"]


def _apply_default_order_by_sync(
    repository_class: type,
    default_order_by: str | None,
    order_params: Dict[str, Any],
) -> None:
    """Apply default order_by when missing (sync).

    Note: Passes the order_by string directly to repom.
    repom will parse it via parse_order_by() internally.
    This avoids SQLAlchemy object boolean evaluation issues in repom.
    """
    if not default_order_by or order_params.get("order_by"):
        return

    # Pass string directly - repom will handle parsing
    order_params["order_by"] = default_order_by


def list_endpoint(
    repository_class: type,
    query_modifier: Callable[[Dict[str, Any], Any], None] | None = None,
    include_count: bool = False,
    default_order_by: str | None = None,
):
    """List retrieval endpoint decorator with automatic pagination, filtering, and sorting."""

    def decorator(func: Callable):
        required_params = {"pagination", "order_params"}
        missing_params = required_params.difference(inspect.signature(func).parameters)
        if missing_params:
            missing = ", ".join(f"'{name}'" for name in sorted(missing_params))
            raise TypeError(
                "list_endpoint requires endpoint parameters 'pagination' and "
                f"'order_params'; missing {missing}."
            )

        def _prepare_params(kwargs: dict) -> tuple[Any, Any, Any, Any, bool]:
            pagination = kwargs.get("pagination")
            order_params = kwargs.get("order_params")
            filter_params = kwargs.get("filter_params")
            session = kwargs.get("session")
            runtime_include_count = kwargs.get("include_count", include_count)

            if pagination is None:
                raise TypeError("list_endpoint requires a non-None 'pagination' value.")
            if order_params is None:
                raise TypeError("list_endpoint requires a non-None 'order_params' value.")

            if default_order_by and not order_params.get("order_by"):
                _apply_default_order_by_sync(
                    repository_class, default_order_by, order_params
                )

            return pagination, order_params, filter_params, session, runtime_include_count

        async def async_handler(original_sig, args, kwargs):
            pagination, order_params, filter_params, session, runtime_include_count = (
                _prepare_params(kwargs)
            )

            result = await async_find_and_serialize(
                repository_class,
                filter_params,
                pagination,
                order_params,
                record_modifier=None,
                query_modifier=query_modifier,
                include_count=runtime_include_count,
                session=session,
            )

            return await _call_with_optional_result_async(
                func, original_sig, "_list_result", result, args, kwargs, remove_model=False
            )

        def sync_handler(original_sig, args, kwargs):
            pagination, order_params, filter_params, session, runtime_include_count = (
                _prepare_params(kwargs)
            )

            result = find_and_serialize(
                repository_class,
                filter_params,
                pagination,
                order_params,
                record_modifier=None,
                query_modifier=query_modifier,
                include_count=runtime_include_count,
                session=session,
            )

            return _call_with_optional_result(
                func, original_sig, "_list_result", result, args, kwargs, remove_model=False
            )

        return _decorate_endpoint(
            func,
            result_param_name="_list_result",
            sync_handler=sync_handler,
            async_handler=async_handler,
        )

    return decorator
