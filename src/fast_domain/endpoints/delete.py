from __future__ import annotations

from typing import Callable

from .base import (
    _call_with_optional_result,
    _call_with_optional_result_async,
    _decorate_endpoint,
    _fetch_model_by_lookup,
    _fetch_model_by_lookup_async,
    _run_write_operation_async,
    _run_write_operation_sync,
)

__all__ = ["delete_endpoint"]


def delete_endpoint(
    repository_class: type,
    lookup_field: str = "id",
):
    """Delete endpoint decorator with automatic fetching, deletion, and response generation."""

    def decorator(func: Callable):
        async def _perform_delete_async(original_sig, args, kwargs, session):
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

        def _perform_delete(original_sig, args, kwargs, session):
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

        async def async_handler(original_sig, args, kwargs):
            session = kwargs.get("session")

            async def operation(session_ctx):
                return await _perform_delete_async(original_sig, args, kwargs, session_ctx)

            return await _run_write_operation_async(session, operation)

        def sync_handler(original_sig, args, kwargs):
            session = kwargs.get("session")

            def operation(session_ctx):
                return _perform_delete(original_sig, args, kwargs, session_ctx)

            return _run_write_operation_sync(session, operation)

        return _decorate_endpoint(
            func,
            result_param_name="_deleted_result",
            sync_handler=sync_handler,
            async_handler=async_handler,
        )

    return decorator
