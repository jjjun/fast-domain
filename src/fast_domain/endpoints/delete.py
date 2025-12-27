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

__all__ = ["delete_endpoint"]


def delete_endpoint(
    repository_class: type,
    lookup_field: str = "id",
):
    """Delete endpoint decorator with automatic fetching, deletion, and response generation."""

    def decorator(func: Callable):
        original_sig = inspect.signature(func)

        if inspect.iscoroutinefunction(func):

            @wraps(func)
            async def async_wrapper(*args, **kwargs):
                session = kwargs.get("session")
                repo, model = await _fetch_model_by_lookup_async(
                    repository_class, lookup_field, kwargs, original_sig, session
                )

                serialized = model.to_dict()

                await repo.remove(model)

                result = {
                    "item": serialized,
                    "_model": model,
                    "success": True,
                    "message": f"{repo.model.__name__} deleted successfully",
                }

                return await _call_with_optional_result_async(
                    func, original_sig, "_deleted_result", result, args, kwargs
                )

            _hide_parameter_from_signature(func, "_deleted_result", async_wrapper)
            return async_wrapper

        @wraps(func)
        def sync_wrapper(*args, **kwargs):
            session = kwargs.get("session")
            repo, model = _fetch_model_by_lookup(
                repository_class, lookup_field, kwargs, original_sig, session
            )

            serialized = model.to_dict()

            repo.remove(model)

            result = {
                "item": serialized,
                "_model": model,
                "success": True,
                "message": f"{repo.model.__name__} deleted successfully",
            }

            return _call_with_optional_result(
                func, original_sig, "_deleted_result", result, args, kwargs
            )

        _hide_parameter_from_signature(func, "_deleted_result", sync_wrapper)
        return sync_wrapper

    return decorator
