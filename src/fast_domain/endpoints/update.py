from __future__ import annotations

import inspect
from functools import wraps
from typing import Any, Callable, Iterable

from fastapi import HTTPException
from pydantic import BaseModel
from repom.database import _db_manager

from fast_domain.dependencies import update_model_fields

from .base import (
    _call_with_optional_result,
    _call_with_optional_result_async,
    _fetch_model_by_lookup,
    _fetch_model_by_lookup_async,
    _hide_parameter_from_signature,
)

__all__ = ["update_endpoint"]


def update_endpoint(
    repository_class: type,
    lookup_field: str = "id",
    array_fields: Iterable[str] | None = None,
    exclude_fields: Iterable[str] | None = None,
    pre_save_validator: Callable[[Any, BaseModel, Any], None] | None = None,
):
    """Update endpoint decorator with automatic fetching, updating, and validation."""

    def decorator(func: Callable):
        original_sig = inspect.signature(func)

        def _find_model_update(kwargs: dict, param_names: list[str]) -> BaseModel:
            model_update = None
            for param_name in param_names[1:]:
                param_value = kwargs.get(param_name)
                if param_value is not None and isinstance(param_value, BaseModel):
                    model_update = param_value
                    break

            if model_update is None:
                raise HTTPException(status_code=400, detail="Update data not provided")

            return model_update

        def _validate_and_update_model(
            repo: Any,
            model: Any,
            model_update: BaseModel,
            *,
            array_fields: Iterable[str] | None,
            exclude_fields: Iterable[str] | None,
            pre_save_validator: Callable[[Any, BaseModel, Any], None] | None,
        ) -> None:
            update_model_fields(
                model,
                model_update,
                array_fields=array_fields,
                exclude_fields=exclude_fields,
            )

            if pre_save_validator:
                pre_save_validator(model, model_update, repo)

        if inspect.iscoroutinefunction(func):

            async def _execute_async(session: Any, args: tuple, kwargs: dict) -> dict:
                param_names = list(original_sig.parameters.keys())

                repo, model = await _fetch_model_by_lookup_async(
                    repository_class, lookup_field, kwargs, original_sig, session
                )

                model_update = _find_model_update(kwargs, param_names)

                _validate_and_update_model(
                    repo,
                    model,
                    model_update,
                    array_fields=array_fields,
                    exclude_fields=exclude_fields,
                    pre_save_validator=pre_save_validator,
                )

                await repo.save(model)

                result = {"item": model.to_dict()}

                return await _call_with_optional_result_async(
                    func, original_sig, "_updated_result", result, args, kwargs
                )

            @wraps(func)
            async def async_wrapper(*args, **kwargs):
                session = kwargs.get("session")

                if session is not None:
                    return await _execute_async(session, args, kwargs)

                async with _db_manager.get_async_session() as session_ctx:
                    return await _execute_async(session_ctx, args, kwargs)

            _hide_parameter_from_signature(func, "_updated_result", async_wrapper)
            return async_wrapper

        def _execute_sync(session: Any, args: tuple, kwargs: dict) -> dict:
            param_names = list(original_sig.parameters.keys())

            repo, model = _fetch_model_by_lookup(
                repository_class, lookup_field, kwargs, original_sig, session
            )

            model_update = _find_model_update(kwargs, param_names)

            _validate_and_update_model(
                repo,
                model,
                model_update,
                array_fields=array_fields,
                exclude_fields=exclude_fields,
                pre_save_validator=pre_save_validator,
            )

            repo.save(model)

            result = {"item": model.to_dict()}

            return _call_with_optional_result(
                func, original_sig, "_updated_result", result, args, kwargs
            )

        @wraps(func)
        def sync_wrapper(*args, **kwargs):
            session = kwargs.get("session")
            if session is not None:
                return _execute_sync(session, args, kwargs)

            with _db_manager.get_sync_session() as session_ctx:
                return _execute_sync(session_ctx, args, kwargs)

        _hide_parameter_from_signature(func, "_updated_result", sync_wrapper)
        return sync_wrapper

    return decorator
