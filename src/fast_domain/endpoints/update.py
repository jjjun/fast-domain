from __future__ import annotations

import inspect
from functools import wraps
from typing import Any, Callable, Iterable

from fastapi import HTTPException
from pydantic import BaseModel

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

        if inspect.iscoroutinefunction(func):

            @wraps(func)
            async def async_wrapper(*args, **kwargs):
                session = kwargs.get("session")
                param_names = list(original_sig.parameters.keys())

                repo, model = await _fetch_model_by_lookup_async(
                    repository_class, lookup_field, kwargs, original_sig, session
                )

                model_update = None
                for param_name in param_names[1:]:
                    param_value = kwargs.get(param_name)
                    if param_value is not None and isinstance(param_value, BaseModel):
                        model_update = param_value
                        break

                if model_update is None:
                    raise HTTPException(status_code=400, detail="Update data not provided")

                update_model_fields(
                    model,
                    model_update,
                    array_fields=array_fields,
                    exclude_fields=exclude_fields,
                )

                if pre_save_validator:
                    pre_save_validator(model, model_update, repo)

                await repo.save(model)

                result = {"item": model.to_dict()}

                return await _call_with_optional_result_async(
                    func, original_sig, "_updated_result", result, args, kwargs
                )

            _hide_parameter_from_signature(func, "_updated_result", async_wrapper)
            return async_wrapper

        @wraps(func)
        def sync_wrapper(*args, **kwargs):
            session = kwargs.get("session")
            param_names = list(original_sig.parameters.keys())

            repo, model = _fetch_model_by_lookup(
                repository_class, lookup_field, kwargs, original_sig, session
            )

            model_update = None
            for param_name in param_names[1:]:
                param_value = kwargs.get(param_name)
                if param_value is not None and isinstance(param_value, BaseModel):
                    model_update = param_value
                    break

            if model_update is None:
                raise HTTPException(status_code=400, detail="Update data not provided")

            update_model_fields(
                model,
                model_update,
                array_fields=array_fields,
                exclude_fields=exclude_fields,
            )

            if pre_save_validator:
                pre_save_validator(model, model_update, repo)

            repo.save(model)

            result = {"item": model.to_dict()}

            return _call_with_optional_result(
                func, original_sig, "_updated_result", result, args, kwargs
            )

        _hide_parameter_from_signature(func, "_updated_result", sync_wrapper)
        return sync_wrapper

    return decorator
