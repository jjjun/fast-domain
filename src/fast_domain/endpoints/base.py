from __future__ import annotations

import inspect
from typing import Any, Callable

from fastapi import HTTPException
from repom.database import (
    get_reusable_async_session,
    get_reusable_async_transaction,
    get_reusable_sync_session,
    get_reusable_sync_transaction,
)
from repom.repositories import create_repository_instance
from sqlalchemy.exc import IntegrityError

from fast_domain.exceptions import is_unique_violation

__all__ = [
    "_decorate_endpoint",
    "_hide_parameter_from_signature",
    "_run_write_operation_sync",
    "_run_write_operation_async",
    "_handle_integrity_error",
    "_handle_integrity_error_async",
    "_call_pre_save_validator",
    "_call_pre_save_validator_async",
    "_call_with_optional_result",
    "_call_with_optional_result_async",
    "_fetch_model_by_lookup",
    "_fetch_model_by_lookup_async",
]


def _decorate_endpoint(
    func: Callable,
    *,
    result_param_name: str,
    sync_handler: Callable[[inspect.Signature, tuple, dict], dict],
    async_handler: Callable[[inspect.Signature, tuple, dict], Any],
) -> Callable:
    """Create a sync or async endpoint wrapper and hide injected result params."""
    original_sig = inspect.signature(func)

    if inspect.iscoroutinefunction(func):
        from functools import wraps

        @wraps(func)
        async def async_wrapper(*args, **kwargs):
            return await async_handler(original_sig, args, kwargs)

        _hide_parameter_from_signature(func, result_param_name, async_wrapper)
        return async_wrapper

    from functools import wraps

    @wraps(func)
    def sync_wrapper(*args, **kwargs):
        return sync_handler(original_sig, args, kwargs)

    _hide_parameter_from_signature(func, result_param_name, sync_wrapper)
    return sync_wrapper


def _duplicate_error_detail(repo: Any, unique_fields: list[str] | None = None) -> str:
    if unique_fields:
        field_name = unique_fields[0]
        return f"{repo.model.__name__} with this {field_name} already exists"
    return f"Duplicate {repo.model.__name__.lower()} detected"


def _handle_integrity_error(
    session: Any,
    repo: Any,
    exc: IntegrityError,
    unique_fields: list[str] | None,
) -> None:
    """Answer a unique-constraint violation with a 400 response.

    The session is rolled back before the detail text is built from ``repo``
    and ``unique_fields``. Any other ``IntegrityError`` is left alone: the
    function returns and the caller re-raises it.
    """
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
    unique_fields: list[str] | None,
) -> None:
    """Async version of ``_handle_integrity_error``; awaits the rollback."""
    if not is_unique_violation(exc):
        return
    await session.rollback()
    raise HTTPException(
        status_code=400,
        detail=_duplicate_error_detail(repo, unique_fields),
    ) from exc


def _call_pre_save_validator(validator: Callable[..., Any] | None, *args: Any) -> None:
    if validator is None:
        return

    result = validator(*args)
    if inspect.isawaitable(result):
        if inspect.iscoroutine(result):
            result.close()
        raise TypeError(
            "pre_save_validator returned an awaitable for a sync endpoint; "
            "use an async endpoint"
        )


async def _call_pre_save_validator_async(
    validator: Callable[..., Any] | None,
    *args: Any,
) -> None:
    if validator is None:
        return

    result = validator(*args)
    if inspect.isawaitable(result):
        await result


def _hide_parameter_from_signature(
    func: Callable,
    param_name: str,
    wrapper: Callable | None = None,
) -> inspect.Signature:
    """Hide a parameter from function signature for FastAPI inspection."""
    sig = inspect.signature(func)
    new_params = [param for name, param in sig.parameters.items() if name != param_name]
    new_sig = sig.replace(parameters=new_params)

    func.__signature__ = new_sig

    if wrapper is not None:
        wrapper.__signature__ = new_sig

    return sig


def _refresh_result_model_sync(session: Any, result: dict) -> None:
    if result and "_model" in result:
        session.refresh(result["_model"])
        result["item"] = result["_model"].to_dict()


async def _refresh_result_model_async(session: Any, result: dict) -> None:
    if result and "_model" in result:
        await session.refresh(result["_model"])
        result["item"] = result["_model"].to_dict()


def _finalize_optional_result(
    result: dict,
    custom_result: dict | None,
    *,
    remove_model: bool,
) -> dict:
    final_result = custom_result if custom_result is not None else result
    if remove_model:
        final_result.pop("_model", None)
    return final_result


def _run_write_operation_sync(
    session: Any | None,
    operation: Callable[[Any], dict],
    *,
    refresh_model: bool = False,
    integrity_error_handler: Callable[[Any, IntegrityError], None] | None = None,
) -> dict:
    """Run a write operation using an external session or internal transaction."""
    if session is not None:
        result = operation(session)
        try:
            session.commit()
        except IntegrityError as exc:
            if integrity_error_handler is None:
                raise
            integrity_error_handler(session, exc)
            raise
        if refresh_model:
            _refresh_result_model_sync(session, result)
        return result

    operation_succeeded = False
    try:
        with get_reusable_sync_transaction() as session_ctx:
            result = operation(session_ctx)
            operation_succeeded = True
            return result
    except IntegrityError as exc:
        if operation_succeeded and integrity_error_handler is not None:
            integrity_error_handler(session_ctx, exc)
        raise


async def _run_write_operation_async(
    session: Any | None,
    operation: Callable[[Any], Any],
    *,
    refresh_model: bool = False,
    integrity_error_handler: Callable[[Any, IntegrityError], Any] | None = None,
) -> dict:
    """Run an async write operation using an external session or internal transaction."""
    if session is not None:
        result = await operation(session)
        try:
            await session.commit()
        except IntegrityError as exc:
            if integrity_error_handler is None:
                raise
            await integrity_error_handler(session, exc)
            raise
        if refresh_model:
            await _refresh_result_model_async(session, result)
        return result

    operation_succeeded = False
    try:
        async with get_reusable_async_transaction() as session_ctx:
            result = await operation(session_ctx)
            operation_succeeded = True
            return result
    except IntegrityError as exc:
        if operation_succeeded and integrity_error_handler is not None:
            await integrity_error_handler(session_ctx, exc)
        raise


def _get_lookup_value(kwargs: dict, sig: inspect.Signature) -> Any:
    param_names = list(sig.parameters.keys())
    return kwargs.get(param_names[0]) if param_names else None


def _raise_if_model_missing(repo: Any, model: Any) -> None:
    if not model:
        raise HTTPException(
            status_code=404,
            detail=f"{repo.model.__name__} not found",
        )


def _call_with_optional_result(
    func: Callable,
    sig: inspect.Signature,
    result_param_name: str,
    result: dict,
    args: tuple,
    kwargs: dict,
    remove_model: bool = True,
) -> dict:
    """Execute function with optional result parameter injection."""
    if result_param_name in sig.parameters:
        kwargs[result_param_name] = result
        custom_result = func(*args, **kwargs)
        return _finalize_optional_result(
            result,
            custom_result,
            remove_model=remove_model,
        )

    return _finalize_optional_result(result, None, remove_model=remove_model)


async def _call_with_optional_result_async(
    func: Callable,
    sig: inspect.Signature,
    result_param_name: str,
    result: dict,
    args: tuple,
    kwargs: dict,
    remove_model: bool = True,
) -> dict:
    """Execute async function with optional result parameter injection."""
    if result_param_name in sig.parameters:
        kwargs[result_param_name] = result
        custom_result = await func(*args, **kwargs)
        return _finalize_optional_result(
            result,
            custom_result,
            remove_model=remove_model,
        )

    return _finalize_optional_result(result, None, remove_model=remove_model)


async def _fetch_model_by_lookup_async(
    repository_class: type,
    lookup_field: str,
    kwargs: dict,
    sig: inspect.Signature,
    session: Any | None,
) -> tuple[Any, Any]:
    """Fetch a model using repository lookup (async version)."""
    lookup_value = _get_lookup_value(kwargs, sig)

    if lookup_value is None:
        raise HTTPException(status_code=400, detail="Lookup value not provided")

    if session is not None:
        repo = create_repository_instance(repository_class, session)
        model = await repo.get_by(lookup_field, lookup_value, single=True)
        _raise_if_model_missing(repo, model)
        return repo, model

    async with get_reusable_async_session() as session:
        repo = create_repository_instance(repository_class, session)
        model = await repo.get_by(lookup_field, lookup_value, single=True)
        _raise_if_model_missing(repo, model)

    return repo, model


def _fetch_model_by_lookup(
    repository_class: type,
    lookup_field: str,
    kwargs: dict,
    sig: inspect.Signature,
    session: Any | None,
) -> tuple[Any, Any]:
    """Fetch a model using repository lookup (sync version)."""
    lookup_value = _get_lookup_value(kwargs, sig)

    if lookup_value is None:
        raise HTTPException(status_code=400, detail="Lookup value not provided")

    if session is not None:
        repo = create_repository_instance(repository_class, session)
        model = repo.get_by(lookup_field, lookup_value, single=True)
        _raise_if_model_missing(repo, model)
        return repo, model

    with get_reusable_sync_session() as session:
        repo = create_repository_instance(repository_class, session)
        model = repo.get_by(lookup_field, lookup_value, single=True)
        _raise_if_model_missing(repo, model)

    return repo, model
