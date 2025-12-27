from __future__ import annotations

import inspect
from functools import wraps
from typing import Callable

from .base import (
    _call_with_optional_result,
    _call_with_optional_result_async,
    _fetch_model_by_lookup,
    _fetch_model_by_lookup_async,
    _hide_parameter_from_signature,
)

__all__ = ["read_endpoint"]


def read_endpoint(
    repository_class: type,
    lookup_field: str = "id",
):
    """Single item retrieval endpoint decorator with automatic fetching and 404 handling."""

    def decorator(func: Callable):
        original_sig = inspect.signature(func)

        if inspect.iscoroutinefunction(func):

            @wraps(func)
            async def async_wrapper(*args, **kwargs):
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

            _hide_parameter_from_signature(func, "_item_result", async_wrapper)
            return async_wrapper

        @wraps(func)
        def sync_wrapper(*args, **kwargs):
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

        _hide_parameter_from_signature(func, "_item_result", sync_wrapper)
        return sync_wrapper

    return decorator
