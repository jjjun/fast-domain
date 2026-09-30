from __future__ import annotations

from typing import Any, Callable, List

from fastapi import HTTPException
from repom.repositories import create_repository_instance
from sqlalchemy.exc import IntegrityError

from .base import (
    _call_with_optional_result,
    _call_with_optional_result_async,
    _decorate_endpoint,
    _duplicate_error_detail,
    _run_write_operation_async,
    _run_write_operation_sync,
)

__all__ = ["create_endpoint"]


def create_endpoint(
    repository_class: type,
    unique_fields: List[str] | None = None,
    pre_save_validator: Callable[[Any, Any], None] | None = None,
):
    """Create endpoint decorator with automatic saving and validation."""

    def decorator(func: Callable):
        def _get_payload(original_sig, kwargs):
            param_names = list(original_sig.parameters.keys())
            payload = kwargs.get(param_names[0]) if param_names else None

            if payload is None:
                raise HTTPException(status_code=400, detail="Payload is required")

            return payload

        async def _perform_create_async(repo, payload):
            if pre_save_validator:
                pre_save_validator(payload, repo)
            try:
                item = await repo.dict_save(payload.model_dump())
                return {
                    "item": item.to_dict(),
                    "_model": item,
                }
            except IntegrityError as exc:
                raise HTTPException(
                    status_code=400,
                    detail=_duplicate_error_detail(repo, unique_fields),
                ) from exc

        def _perform_create(repo, payload):
            if pre_save_validator:
                pre_save_validator(payload, repo)
            try:
                item = repo.dict_save(payload.model_dump())
                return {
                    "item": item.to_dict(),
                    "_model": item,
                }
            except IntegrityError as exc:
                raise HTTPException(
                    status_code=400,
                    detail=_duplicate_error_detail(repo, unique_fields),
                ) from exc

        async def async_handler(original_sig, args, kwargs):
            payload = _get_payload(original_sig, kwargs)
            session = kwargs.get("session")

            async def operation(session_ctx):
                repo = create_repository_instance(repository_class, session_ctx)
                return await _perform_create_async(repo, payload)

            result = await _run_write_operation_async(session, operation, refresh_model=True)

            return await _call_with_optional_result_async(
                func,
                original_sig,
                "_created_result",
                result,
                args,
                kwargs,
            )

        def sync_handler(original_sig, args, kwargs):
            payload = _get_payload(original_sig, kwargs)
            session = kwargs.get("session")

            def operation(session_ctx):
                repo = create_repository_instance(repository_class, session_ctx)
                return _perform_create(repo, payload)

            result = _run_write_operation_sync(session, operation, refresh_model=True)

            return _call_with_optional_result(
                func, original_sig, "_created_result", result, args, kwargs
            )

        return _decorate_endpoint(
            func,
            result_param_name="_created_result",
            sync_handler=sync_handler,
            async_handler=async_handler,
        )

    return decorator
