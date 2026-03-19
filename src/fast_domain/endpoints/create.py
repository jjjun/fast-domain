from __future__ import annotations

import inspect
from functools import wraps
from typing import Any, Callable, List

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from fast_domain.dependencies import create_repository_instance
from repom.database import _db_manager, get_reusable_sync_transaction

from .base import (
    _call_with_optional_result,
    _call_with_optional_result_async,
    _hide_parameter_from_signature,
)

__all__ = ["create_endpoint"]


def create_endpoint(
    repository_class: type,
    unique_fields: List[str] | None = None,
    pre_save_validator: Callable[[Any, Any], None] | None = None,
):
    """Create endpoint decorator with automatic saving and validation."""

    def decorator(func: Callable):
        original_sig = inspect.signature(func)

        if inspect.iscoroutinefunction(func):

            @wraps(func)
            async def async_wrapper(*args, **kwargs):
                session = kwargs.get("session")
                param_names = list(original_sig.parameters.keys())
                payload = kwargs.get(param_names[0]) if param_names else None

                if payload is None:
                    raise HTTPException(status_code=400, detail="Payload is required")

                async def _perform_create_async(repo, payload):
                    if pre_save_validator:
                        pre_save_validator(payload, repo)
                    try:
                        item = await repo.dict_save(payload.model_dump())
                        return {
                            "item": item.to_dict(),
                            "_model": item,
                        }
                    except IntegrityError:
                        if unique_fields:
                            field_name = unique_fields[0]
                            detail = f"{repo.model.__name__} with this {field_name} already exists"
                        else:
                            detail = f"Duplicate {repo.model.__name__.lower()} detected"
                        raise HTTPException(status_code=400, detail=detail)

                async def _execute_async(session, args, kwargs):
                    if session is not None:
                        # 外部セッション使用時
                        repo = create_repository_instance(repository_class, session)
                        result = await _perform_create_async(repo, payload)

                        # 外部セッションでは明示的に commit & refresh
                        await session.commit()
                        await session.refresh(result['_model'])
                        # refresh後にto_dict()を再実行してDB自動生成値を取得
                        result['item'] = result['_model'].to_dict()
                        return result

                    # 内部セッション使用時: get_async_transaction() で自動commit
                    async with _db_manager.get_async_transaction() as session_ctx:
                        repo = create_repository_instance(repository_class, session_ctx)
                        return await _perform_create_async(repo, payload)

                result = await _execute_async(session, args, kwargs)

                return await _call_with_optional_result_async(
                    func,
                    original_sig,
                    "_created_result",
                    result,
                    args,
                    kwargs,
                )

            _hide_parameter_from_signature(func, "_created_result", async_wrapper)
            return async_wrapper

        @wraps(func)
        def sync_wrapper(*args, **kwargs):
            session = kwargs.get("session")
            param_names = list(original_sig.parameters.keys())
            payload = kwargs.get(param_names[0]) if param_names else None

            if payload is None:
                raise HTTPException(status_code=400, detail="Payload is required")

            def _perform_create(repo, payload):
                if pre_save_validator:
                    pre_save_validator(payload, repo)
                try:
                    item = repo.dict_save(payload.model_dump())
                    return {
                        "item": item.to_dict(),
                        "_model": item,
                    }
                except IntegrityError:
                    if unique_fields:
                        field_name = unique_fields[0]
                        detail = f"{repo.model.__name__} with this {field_name} already exists"
                    else:
                        detail = f"Duplicate {repo.model.__name__.lower()} detected"
                    raise HTTPException(status_code=400, detail=detail)

            def _execute_sync(session, args, kwargs):
                if session is not None:
                    # 外部セッション使用時
                    repo = create_repository_instance(repository_class, session)
                    result = _perform_create(repo, payload)

                    # 外部セッションでは明示的に commit & refresh
                    session.commit()
                    session.refresh(result['_model'])
                    # refresh後にto_dict()を再実行してDB自動生成値を取得
                    result['item'] = result['_model'].to_dict()
                    return result

                # 内部セッション使用時: get_sync_transaction() で自動commit
                with get_reusable_sync_transaction() as session_ctx:
                    repo = create_repository_instance(repository_class, session_ctx)
                    return _perform_create(repo, payload)

            result = _execute_sync(session, args, kwargs)

            return _call_with_optional_result(
                func, original_sig, "_created_result", result, args, kwargs
            )

        _hide_parameter_from_signature(func, "_created_result", sync_wrapper)
        return sync_wrapper

    return decorator
