from __future__ import annotations

from typing import Any, Callable, Iterable

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError

from fast_domain.dependencies import (
    _DEFAULT_ALLOWED_FIELDS,
    _UseModelAllowlist,
    update_model_fields,
)
from fast_domain.exceptions import ValidationError, is_unique_violation

from .base import (
    _call_pre_save_validator,
    _call_pre_save_validator_async,
    _call_with_optional_result,
    _call_with_optional_result_async,
    _decorate_endpoint,
    _duplicate_error_detail,
    _fetch_model_by_lookup,
    _fetch_model_by_lookup_async,
    _run_write_operation_async,
    _run_write_operation_sync,
)

__all__ = ["update_endpoint"]


def update_endpoint(
    repository_class: type,
    lookup_field: str = "id",
    array_fields: Iterable[str] | None = None,
    exclude_fields: Iterable[str] | None = None,
    pre_save_validator: Callable[[Any, BaseModel, Any], Any] | None = None,
    unique_fields: list[str] | None = None,
    allowed_fields: Iterable[str] | None | _UseModelAllowlist = _DEFAULT_ALLOWED_FIELDS,
):
    """Update endpoint decorator with automatic fetching, updating, and validation."""

    def decorator(func: Callable):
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
        ) -> None:
            try:
                update_model_fields(
                    model,
                    model_update,
                    array_fields=array_fields,
                    exclude_fields=exclude_fields,
                    allowed_fields=allowed_fields,
                )
            except ValidationError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

            _call_pre_save_validator(pre_save_validator, model, model_update, repo)

        async def _validate_and_update_model_async(
            repo: Any,
            model: Any,
            model_update: BaseModel,
        ) -> None:
            try:
                update_model_fields(
                    model,
                    model_update,
                    array_fields=array_fields,
                    exclude_fields=exclude_fields,
                    allowed_fields=allowed_fields,
                )
            except ValidationError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

            await _call_pre_save_validator_async(pre_save_validator, model, model_update, repo)

        def _handle_integrity_error(session: Any, repo: Any, exc: IntegrityError) -> None:
            if not is_unique_violation(exc):
                return
            session.rollback()
            raise HTTPException(
                status_code=400,
                detail=_duplicate_error_detail(repo, unique_fields),
            ) from exc

        async def _handle_integrity_error_async(
            session: Any,
            repo: Any,
            exc: IntegrityError,
        ) -> None:
            if not is_unique_violation(exc):
                return
            await session.rollback()
            raise HTTPException(
                status_code=400,
                detail=_duplicate_error_detail(repo, unique_fields),
            ) from exc

        async def _perform_update_async(original_sig, args, kwargs, session, repo_holder):
            param_names = list(original_sig.parameters.keys())
            repo, model = await _fetch_model_by_lookup_async(
                repository_class, lookup_field, kwargs, original_sig, session
            )
            repo_holder["repo"] = repo
            model_update = _find_model_update(kwargs, param_names)
            await _validate_and_update_model_async(repo, model, model_update)

            try:
                await repo.save(model)
                await session.flush()
            except IntegrityError as exc:
                await _handle_integrity_error_async(session, repo, exc)
                raise

            result = {"item": model.to_dict(), "_model": model}
            return await _call_with_optional_result_async(
                func, original_sig, "_updated_result", result, args, kwargs
            )

        def _perform_update(original_sig, args, kwargs, session, repo_holder):
            param_names = list(original_sig.parameters.keys())
            repo, model = _fetch_model_by_lookup(
                repository_class, lookup_field, kwargs, original_sig, session
            )
            repo_holder["repo"] = repo
            model_update = _find_model_update(kwargs, param_names)
            _validate_and_update_model(repo, model, model_update)

            try:
                repo.save(model)
                session.flush()
            except IntegrityError as exc:
                _handle_integrity_error(session, repo, exc)
                raise

            result = {"item": model.to_dict(), "_model": model}
            return _call_with_optional_result(
                func, original_sig, "_updated_result", result, args, kwargs
            )

        async def async_handler(original_sig, args, kwargs):
            session = kwargs.get("session")
            repo_holder = {}

            async def operation(session_ctx):
                return await _perform_update_async(
                    original_sig,
                    args,
                    kwargs,
                    session_ctx,
                    repo_holder,
                )

            async def integrity_error_handler(session_ctx, exc):
                await _handle_integrity_error_async(session_ctx, repo_holder["repo"], exc)

            return await _run_write_operation_async(
                session,
                operation,
                refresh_model=True,
                integrity_error_handler=integrity_error_handler,
            )

        def sync_handler(original_sig, args, kwargs):
            session = kwargs.get("session")
            repo_holder = {}

            def operation(session_ctx):
                return _perform_update(
                    original_sig,
                    args,
                    kwargs,
                    session_ctx,
                    repo_holder,
                )

            def integrity_error_handler(session_ctx, exc):
                _handle_integrity_error(session_ctx, repo_holder["repo"], exc)

            return _run_write_operation_sync(
                session,
                operation,
                refresh_model=True,
                integrity_error_handler=integrity_error_handler,
            )

        return _decorate_endpoint(
            func,
            result_param_name="_updated_result",
            sync_handler=sync_handler,
            async_handler=async_handler,
        )

    return decorator
