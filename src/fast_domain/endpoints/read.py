from __future__ import annotations

from typing import Callable

from .base import (
    _call_with_optional_result,
    _call_with_optional_result_async,
    _decorate_endpoint,
    _fetch_model_by_lookup,
    _fetch_model_by_lookup_async,
)

__all__ = ["read_endpoint"]


def read_endpoint(
    repository_class: type,
    lookup_field: str = "id",
):
    """Single item retrieval endpoint decorator with automatic fetching and 404 handling."""

    def decorator(func: Callable):
        async def async_handler(original_sig, args, kwargs):
            session = kwargs.get("session")
            repo, model = await _fetch_model_by_lookup_async(
                repository_class, lookup_field, kwargs, original_sig, session
            )

            result = {
                "item": model.to_dict(),
                "_model": model,
            }

            return await _call_with_optional_result_async(
                func, original_sig, "_item_result", result, args, kwargs
            )

        def sync_handler(original_sig, args, kwargs):
            session = kwargs.get("session")
            repo, model = _fetch_model_by_lookup(
                repository_class, lookup_field, kwargs, original_sig, session
            )

            result = {
                "item": model.to_dict(),
                "_model": model,
            }

            return _call_with_optional_result(
                func, original_sig, "_item_result", result, args, kwargs
            )

        return _decorate_endpoint(
            func,
            result_param_name="_item_result",
            sync_handler=sync_handler,
            async_handler=async_handler,
        )

    return decorator
