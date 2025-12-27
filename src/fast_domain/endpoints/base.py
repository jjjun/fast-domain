from __future__ import annotations

import inspect
from typing import Any, Callable

from fastapi import HTTPException
from repom.database import _db_manager

from fast_domain.dependencies import create_repository_instance

__all__ = [
    "_hide_parameter_from_signature",
    "_call_with_optional_result",
    "_call_with_optional_result_async",
    "_fetch_model_by_lookup",
    "_fetch_model_by_lookup_async",
]


def _hide_parameter_from_signature(
    func: Callable,
    param_name: str,
    wrapper: Callable | None = None,
) -> inspect.Signature:
    """Hide a parameter from function signature for FastAPI inspection."""
    sig = inspect.signature(func)
    new_params = [
        param
        for name, param in sig.parameters.items()
        if name != param_name
    ]
    new_sig = sig.replace(parameters=new_params)

    func.__signature__ = new_sig

    if wrapper is not None:
        wrapper.__signature__ = new_sig

    return sig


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
        if custom_result is not None:
            if remove_model:
                custom_result.pop("_model", None)
            return custom_result

    if remove_model:
        result.pop("_model", None)
    return result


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
        if custom_result is not None:
            if remove_model:
                custom_result.pop("_model", None)
            return custom_result

    if remove_model:
        result.pop("_model", None)
    return result


async def _fetch_model_by_lookup_async(
    repository_class: type,
    lookup_field: str,
    kwargs: dict,
    sig: inspect.Signature,
    session: Any | None,
) -> tuple[Any, Any]:
    """Fetch a model using repository lookup (async version)."""
    param_names = list(sig.parameters.keys())
    lookup_value = kwargs.get(param_names[0]) if param_names else None

    if lookup_value is None:
        raise HTTPException(status_code=400, detail="Lookup value not provided")

    if session is not None:
        repo = create_repository_instance(repository_class, session)
    else:
        async with _db_manager.get_async_session() as session:
            repo = create_repository_instance(repository_class, session)
    model = await repo.get_by(lookup_field, lookup_value, single=True)

    if not model:
        raise HTTPException(
            status_code=404,
            detail=f"{repo.model.__name__} not found",
        )

    return repo, model


def _fetch_model_by_lookup(
    repository_class: type,
    lookup_field: str,
    kwargs: dict,
    sig: inspect.Signature,
    session: Any | None,
) -> tuple[Any, Any]:
    """Fetch a model using repository lookup (sync version)."""
    param_names = list(sig.parameters.keys())
    lookup_value = kwargs.get(param_names[0]) if param_names else None

    if lookup_value is None:
        raise HTTPException(status_code=400, detail="Lookup value not provided")

    if session is not None:
        repo = create_repository_instance(repository_class, session)
    else:
        with _db_manager.get_sync_session() as session:
            repo = create_repository_instance(repository_class, session)
    model = repo.get_by(lookup_field, lookup_value, single=True)

    if not model:
        raise HTTPException(
            status_code=404,
            detail=f"{repo.model.__name__} not found",
        )

    return repo, model
