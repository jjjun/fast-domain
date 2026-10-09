from __future__ import annotations

from typing import Any, Callable, List

from fastapi import HTTPException
from repom.repositories import create_repository_instance
from sqlalchemy import inspect as sqlalchemy_inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapper

from fast_domain.exceptions import is_unique_violation

from .base import (
    _call_pre_save_validator,
    _call_pre_save_validator_async,
    _call_with_optional_result,
    _call_with_optional_result_async,
    _decorate_endpoint,
    _duplicate_error_detail,
    _run_write_operation_async,
    _run_write_operation_sync,
)

__all__ = ["create_endpoint"]


def _create_payload_data(repo: Any, payload: Any) -> dict[str, Any]:
    payload_data = payload.model_dump()
    mapper = sqlalchemy_inspect(repo.model, raiseerr=False)
    if not isinstance(mapper, Mapper):
        return payload_data

    schema_fields = type(payload).model_fields
    protected_fields = set()
    for column in mapper.primary_key:
        protected_fields.add(column.name)
        protected_fields.add(column.key)
        protected_fields.add(mapper.get_property_by_column(column).key)
    protected_fields.add("deleted_at")
    return {
        name: value
        for name, value in payload_data.items()
        if name not in protected_fields or name in schema_fields
    }


def create_endpoint(
    repository_class: type,
    unique_fields: List[str] | None = None,
    pre_save_validator: Callable[[Any, Any], Any] | None = None,
):
    """Create endpoint decorator with automatic saving and validation."""

    def decorator(func: Callable):
        def _get_payload(original_sig, kwargs):
            param_names = list(original_sig.parameters.keys())
            payload = kwargs.get(param_names[0]) if param_names else None

            if payload is None:
                raise HTTPException(status_code=400, detail="Payload is required")

            return payload

        def _handle_integrity_error(session, repo, exc):
            if not is_unique_violation(exc):
                return
            session.rollback()
            raise HTTPException(
                status_code=400,
                detail=_duplicate_error_detail(repo, unique_fields),
            ) from exc

        async def _handle_integrity_error_async(session, repo, exc):
            if not is_unique_violation(exc):
                return
            await session.rollback()
            raise HTTPException(
                status_code=400,
                detail=_duplicate_error_detail(repo, unique_fields),
            ) from exc

        async def _perform_create_async(repo, payload, session):
            await _call_pre_save_validator_async(pre_save_validator, payload, repo)
            try:
                item = await repo.dict_save(_create_payload_data(repo, payload))
                return {
                    "item": item.to_dict(),
                    "_model": item,
                }
            except IntegrityError as exc:
                await _handle_integrity_error_async(session, repo, exc)
                raise

        def _perform_create(repo, payload, session):
            _call_pre_save_validator(pre_save_validator, payload, repo)
            try:
                item = repo.dict_save(_create_payload_data(repo, payload))
                return {
                    "item": item.to_dict(),
                    "_model": item,
                }
            except IntegrityError as exc:
                _handle_integrity_error(session, repo, exc)
                raise

        async def async_handler(original_sig, args, kwargs):
            payload = _get_payload(original_sig, kwargs)
            session = kwargs.get("session")
            repo_holder = {}

            async def operation(session_ctx):
                repo = create_repository_instance(repository_class, session_ctx)
                repo_holder["repo"] = repo
                return await _perform_create_async(repo, payload, session_ctx)

            async def integrity_error_handler(session_ctx, exc):
                await _handle_integrity_error_async(session_ctx, repo_holder["repo"], exc)

            result = await _run_write_operation_async(
                session,
                operation,
                refresh_model=True,
                integrity_error_handler=integrity_error_handler,
            )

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
            repo_holder = {}

            def operation(session_ctx):
                repo = create_repository_instance(repository_class, session_ctx)
                repo_holder["repo"] = repo
                return _perform_create(repo, payload, session_ctx)

            def integrity_error_handler(session_ctx, exc):
                _handle_integrity_error(session_ctx, repo_holder["repo"], exc)

            result = _run_write_operation_sync(
                session,
                operation,
                refresh_model=True,
                integrity_error_handler=integrity_error_handler,
            )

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
