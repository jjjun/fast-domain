"""CRUD endpoint decorators for mine-py FastAPI routes.

These decorators reduce boilerplate code in route definitions by handling
common patterns like data fetching, validation, and response formatting.

Dependencies:
- mine_db.BaseRepository: For database operations (dict_save, get_by, remove, save)
- mine_server.dependencies: For find_and_serialize and update_model_fields utilities
"""

from __future__ import annotations

import inspect
from functools import wraps
from typing import Any, Callable, Dict, Iterable, List

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError

# Import db session utilities
from repom.database import get_db_session, get_async_db_session, _db_manager

# Import utilities from mine_server
from fast_domain.dependencies import (
    find_and_serialize,
    async_find_and_serialize,
    update_model_fields,
    create_repository_instance,
)


# --- Helper Functions ---


def _hide_parameter_from_signature(
    func: Callable,
    param_name: str,
    wrapper: Callable | None = None
) -> inspect.Signature:
    """Hide a parameter from function signature for FastAPI inspection.

    This is used to inject internal parameters (like _list_result, _item_result, etc.)
    without exposing them to FastAPI's parameter detection, which would cause
    Pydantic validation errors for names starting with underscores.

    Both func and wrapper signatures are modified to ensure compatibility with
    FastAPI's parameter inspection (which follows __wrapped__) and IDE tools
    (which may inspect wrapper directly).

    See: submod/mine_server/docs/note/signature_modification_pattern.md

    Args:
        func: The original function to modify
        param_name: The parameter name to hide (e.g., '_item_result')
        wrapper: Optional wrapper function to also modify (for safety/IDE support)

    Returns:
        Original signature object (for checking parameter existence)
    """
    sig = inspect.signature(func)
    new_params = [
        param for name, param in sig.parameters.items()
        if name != param_name
    ]
    new_sig = sig.replace(parameters=new_params)

    # Modify func signature (for FastAPI via __wrapped__)
    func.__signature__ = new_sig

    # Also modify wrapper signature (safety + IDE compatibility)
    if wrapper is not None:
        wrapper.__signature__ = new_sig

    return sig  # Return original signature for parameter checking


def _call_with_optional_result(
    func: Callable,
    sig: inspect.Signature,
    result_param_name: str,
    result: dict,
    args: tuple,
    kwargs: dict,
    remove_model: bool = True,
) -> dict:
    """Execute function with optional result parameter injection.

    This implements the "optional post-processing pattern" where endpoint functions
    can optionally receive a result dictionary to perform custom processing.

    Pattern 1 (80% - No parameter):
        Function doesn't have result_param → Return default result (optionally with _model removed)

    Pattern 2 (20% - With parameter):
        Function has result_param → Inject result, call function, return custom result
        If function returns None (just 'pass'), use default result

    Args:
        func: The endpoint function to call
        sig: Original function signature (before hiding parameter)
        result_param_name: Name of result parameter to check/inject (e.g., '_created_result')
        result: Result dict (may contain 'item' and optionally '_model')
        args: Positional arguments to pass to func
        kwargs: Keyword arguments to pass to func
        remove_model: If True, remove '_model' from result before returning (default: True)

    Returns:
        Final result dict
    """
    if result_param_name in sig.parameters:
        # Function accepts result parameter → Give it a chance to post-process
        kwargs[result_param_name] = result
        custom_result = func(*args, **kwargs)
        if custom_result is not None:
            # Remove _model from custom result if requested
            if remove_model:
                custom_result.pop('_model', None)
            return custom_result

    # Return default result (optionally remove internal _model reference)
    if remove_model:
        result.pop('_model', None)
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
    """Execute async function with optional result parameter injection.

    Async version of _call_with_optional_result for async endpoint functions.

    Args:
        func: The async endpoint function to call
        sig: Original function signature (before hiding parameter)
        result_param_name: Name of result parameter to check/inject (e.g., '_created_result')
        result: Result dict (may contain 'item' and optionally '_model')
        args: Positional arguments to pass to func
        kwargs: Keyword arguments to pass to func
        remove_model: If True, remove '_model' from result before returning (default: True)

    Returns:
        Final result dict
    """
    if result_param_name in sig.parameters:
        # Function accepts result parameter → Give it a chance to post-process
        kwargs[result_param_name] = result
        custom_result = await func(*args, **kwargs)
        if custom_result is not None:
            # Remove _model from custom result if requested
            if remove_model:
                custom_result.pop('_model', None)
            return custom_result

    # Return default result (optionally remove internal _model reference)
    if remove_model:
        result.pop('_model', None)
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
        # Use _db_manager for async context manager
        async with _db_manager.get_async_session() as session:
            repo = create_repository_instance(repository_class, session)
    model = await repo.get_by(lookup_field, lookup_value, single=True)

    if not model:
        raise HTTPException(status_code=404, detail=f"{repo.model.__name__} not found")

    return repo, model


def _fetch_model_by_lookup(
    repository_class: type,
    lookup_field: str,
    kwargs: dict,
    sig: inspect.Signature,
    session: Any | None,
) -> tuple[Any, Any]:
    """Fetch a model using repository lookup (sync version).

    This is a common pattern in read/update/delete endpoints where the first
    parameter is the lookup value (e.g., item_id, key, script_id).

    Args:
        repository_class: Repository class to instantiate
        lookup_field: Field name to use for lookup (e.g., "id", "key")
        kwargs: Keyword arguments containing the lookup value
        sig: Function signature to extract parameter name

    Returns:
        Tuple of (repository instance, fetched model)

    Raises:
        HTTPException: 400 if lookup value not provided, 404 if model not found
    """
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
        raise HTTPException(status_code=404, detail=f"{repo.model.__name__} not found")

    return repo, model


def list_endpoint(
    repository_class: type,
    query_modifier: Callable[[Dict[str, Any], Any], None] | None = None,
    include_count: bool = False,
    default_order_by: str | None = None,
):
    """List retrieval endpoint decorator with automatic pagination, filtering, and sorting.

    Supports both sync and async functions via runtime detection.

    Args:
        repository_class: Repository class (e.g., AniWikiTvGroupRepository)
        query_modifier: Optional function to modify query params
        include_count: If True, include total count in response
        default_order_by: Default sort order (e.g., "created_at:desc")

    Optional Result Pattern:
        Add `_list_result: dict = None` parameter to customize response.
        See: /docs/api/decorators.md#list_endpoint

    Example (sync):
        @router.get("/items", response_model=ListResponse)
        @list_endpoint(ItemRepository, default_order_by="created_at:desc")
        def read_items(pagination: dict = Depends(...), ...):
            pass

    Example (async):
        @router.get("/items", response_model=ListResponse)
        @list_endpoint(ItemRepository, default_order_by="created_at:desc")
        async def read_items(pagination: dict = Depends(...), ...):
            pass
    """
    def decorator(func: Callable):
        if inspect.iscoroutinefunction(func):
            # Async version
            @wraps(func)
            async def async_wrapper(*args, **kwargs):
                pagination = kwargs.get('pagination')
                order_params = kwargs.get('order_params')
                filter_params = kwargs.get('filter_params')
                session = kwargs.get('session')

                if default_order_by and not order_params.get('order_by'):
                    if session is not None:
                        repo = create_repository_instance(repository_class, session)
                        try:
                            order_params['order_by'] = repo.parse_order_by(repo.model, default_order_by)
                        except ValueError as e:
                            import logging
                            logging.warning(f"Invalid default_order_by '{default_order_by}' for {repository_class.__name__}: {e}")
                    else:
                        async with _db_manager.get_async_session() as session:
                            repo = create_repository_instance(repository_class, session)
                            try:
                                order_params['order_by'] = repo.parse_order_by(repo.model, default_order_by)
                            except ValueError as e:
                                import logging
                                logging.warning(f"Invalid default_order_by '{default_order_by}' for {repository_class.__name__}: {e}")

                result = await async_find_and_serialize(
                    repository_class,
                    filter_params,
                    pagination,
                    order_params,
                    record_modifier=None,
                    query_modifier=query_modifier,
                    include_count=include_count,
                    session=session,
                )

                sig = inspect.signature(func)
                return await _call_with_optional_result_async(
                    func, sig, '_list_result', result, args, kwargs, remove_model=False
                )
            return async_wrapper
        else:
            # Sync version
            @wraps(func)
            def sync_wrapper(*args, **kwargs):
                pagination = kwargs.get('pagination')
                order_params = kwargs.get('order_params')
                filter_params = kwargs.get('filter_params')
                session = kwargs.get('session')

                if default_order_by and not order_params.get('order_by'):
                    if session is not None:
                        repo = create_repository_instance(repository_class, session)
                        try:
                            order_params['order_by'] = repo.parse_order_by(repo.model, default_order_by)
                        except ValueError as e:
                            import logging
                            logging.warning(f"Invalid default_order_by '{default_order_by}' for {repository_class.__name__}: {e}")
                    else:
                        with _db_manager.get_sync_session() as session:
                            repo = create_repository_instance(repository_class, session)
                            try:
                                order_params['order_by'] = repo.parse_order_by(repo.model, default_order_by)
                            except ValueError as e:
                                import logging
                                logging.warning(f"Invalid default_order_by '{default_order_by}' for {repository_class.__name__}: {e}")

                result = find_and_serialize(
                    repository_class,
                    filter_params,
                    pagination,
                    order_params,
                    record_modifier=None,
                    query_modifier=query_modifier,
                    include_count=include_count,
                    session=session,
                )

                sig = inspect.signature(func)
                return _call_with_optional_result(
                    func, sig, '_list_result', result, args, kwargs, remove_model=False
                )
            return sync_wrapper
    return decorator


def read_endpoint(
    repository_class: type,
    lookup_field: str = "id",
):
    """Single item retrieval endpoint decorator with automatic fetching and 404 handling.

    Supports both sync and async functions via runtime detection.

    Args:
        repository_class: Repository class (e.g., VoiceScriptRepository)
        lookup_field: Field name to use for lookup (default: "id")

    Optional Result Pattern:
        Add `_item_result: dict = None` parameter to customize response.
        See: /docs/api/decorators.md#read_endpoint

    Example (sync):
        @router.get("/items/{item_id}", response_model=ItemResponse)
        @read_endpoint(ItemRepository, lookup_field="id")
        def read_item(item_id: int):
            pass

    Example (async):
        @router.get("/items/{item_id}", response_model=ItemResponse)
        @read_endpoint(ItemRepository, lookup_field="id")
        async def read_item(item_id: int):
            pass
    """
    def decorator(func: Callable):
        original_sig = inspect.signature(func)

        if inspect.iscoroutinefunction(func):
            # Async version
            @wraps(func)
            async def async_wrapper(*args, **kwargs):
                session = kwargs.get('session')
                repo, model = await _fetch_model_by_lookup_async(
                    repository_class, lookup_field, kwargs, original_sig, session
                )

                result = {
                    "item": model.to_dict(),
                    "_model": model
                }

                return await _call_with_optional_result_async(func, original_sig, '_item_result', result, args, kwargs)

            _hide_parameter_from_signature(func, '_item_result', async_wrapper)
            return async_wrapper
        else:
            # Sync version
            @wraps(func)
            def sync_wrapper(*args, **kwargs):
                session = kwargs.get('session')
                repo, model = _fetch_model_by_lookup(
                    repository_class, lookup_field, kwargs, original_sig, session
                )

                result = {
                    "item": model.to_dict(),
                    "_model": model
                }

                return _call_with_optional_result(func, original_sig, '_item_result', result, args, kwargs)

            _hide_parameter_from_signature(func, '_item_result', sync_wrapper)
            return sync_wrapper
    return decorator


def create_endpoint(
    repository_class: type,
    unique_fields: List[str] | None = None,
    pre_save_validator: Callable[[Any, Any], None] | None = None,
):
    """Create endpoint decorator with automatic saving and validation.

    Supports both sync and async functions via runtime detection.

    Args:
        repository_class: Repository class (e.g., VoiceScriptRepository)
        unique_fields: List of unique constraint fields for better error messages
        pre_save_validator: Optional validation function(payload, repo) called before save

    Optional Result Pattern:
        Add `_created_result: dict = None` parameter to customize response.
        See: /docs/api/decorators.md#create_endpoint

    Example (sync):
        @router.post("/items", response_model=ItemResponse)
        @create_endpoint(ItemRepository, unique_fields=["title"])
        def create_item(payload: ItemCreate):
            pass

    Example (async):
        @router.post("/items", response_model=ItemResponse)
        @create_endpoint(ItemRepository, unique_fields=["title"])
        async def create_item(payload: ItemCreate):
            pass
    """
    def decorator(func: Callable):
        original_sig = inspect.signature(func)

        if inspect.iscoroutinefunction(func):
            # Async version
            @wraps(func)
            async def async_wrapper(*args, **kwargs):
                session = kwargs.get('session')
                param_names = list(original_sig.parameters.keys())
                payload = kwargs.get(param_names[0]) if param_names else None

                if payload is None:
                    raise HTTPException(status_code=400, detail="Payload is required")

                if session is not None:
                    repo = create_repository_instance(repository_class, session)

                    if pre_save_validator:
                        pre_save_validator(payload, repo)

                    try:
                        item = await repo.dict_save(payload.model_dump())
                        result = {
                            "item": item.to_dict(),
                            "_model": item
                        }

                        return await _call_with_optional_result_async(func, original_sig, '_created_result', result, args, kwargs)

                    except IntegrityError as e:
                        if unique_fields:
                            field_name = unique_fields[0]
                            detail = f"{repo.model.__name__} with this {field_name} already exists"
                        else:
                            detail = f"Duplicate {repo.model.__name__.lower()} detected"

                        raise HTTPException(status_code=400, detail=detail)
                else:
                    async with _db_manager.get_async_session() as session:
                        repo = create_repository_instance(repository_class, session)

                        if pre_save_validator:
                            pre_save_validator(payload, repo)

                        try:
                            item = await repo.dict_save(payload.model_dump())
                            result = {
                                "item": item.to_dict(),
                                "_model": item
                            }

                            return await _call_with_optional_result_async(func, original_sig, '_created_result', result, args, kwargs)

                        except IntegrityError as e:
                            if unique_fields:
                                field_name = unique_fields[0]
                                detail = f"{repo.model.__name__} with this {field_name} already exists"
                            else:
                                detail = f"Duplicate {repo.model.__name__.lower()} detected"

                            raise HTTPException(status_code=400, detail=detail)

            _hide_parameter_from_signature(func, '_created_result', async_wrapper)
            return async_wrapper
        else:
            # Sync version
            @wraps(func)
            def sync_wrapper(*args, **kwargs):
                session = kwargs.get('session')
                param_names = list(original_sig.parameters.keys())
                payload = kwargs.get(param_names[0]) if param_names else None

                if payload is None:
                    raise HTTPException(status_code=400, detail="Payload is required")

                if session is not None:
                    repo = create_repository_instance(repository_class, session)

                    if pre_save_validator:
                        pre_save_validator(payload, repo)

                    try:
                        item = repo.dict_save(payload.model_dump())
                        result = {
                            "item": item.to_dict(),
                            "_model": item
                        }

                        return _call_with_optional_result(func, original_sig, '_created_result', result, args, kwargs)

                    except IntegrityError as e:
                        if unique_fields:
                            field_name = unique_fields[0]
                            detail = f"{repo.model.__name__} with this {field_name} already exists"
                        else:
                            detail = f"Duplicate {repo.model.__name__.lower()} detected"

                        raise HTTPException(status_code=400, detail=detail)
                else:
                    with _db_manager.get_sync_session() as session:
                        repo = create_repository_instance(repository_class, session)

                        if pre_save_validator:
                            pre_save_validator(payload, repo)

                        try:
                            item = repo.dict_save(payload.model_dump())
                            result = {
                                "item": item.to_dict(),
                                "_model": item
                            }

                            return _call_with_optional_result(func, original_sig, '_created_result', result, args, kwargs)

                        except IntegrityError as e:
                            if unique_fields:
                                field_name = unique_fields[0]
                                detail = f"{repo.model.__name__} with this {field_name} already exists"
                            else:
                                detail = f"Duplicate {repo.model.__name__.lower()} detected"

                            raise HTTPException(status_code=400, detail=detail)

            _hide_parameter_from_signature(func, '_created_result', sync_wrapper)
            return sync_wrapper
    return decorator


def update_endpoint(
    repository_class: type,
    lookup_field: str = "id",
    array_fields: Iterable[str] | None = None,
    exclude_fields: Iterable[str] | None = None,
    pre_save_validator: Callable[[Any, BaseModel, Any], None] | None = None,
):
    """Update endpoint decorator with automatic fetching, updating, and validation.

    Supports both sync and async functions via runtime detection.

    Args:
        repository_class: Repository class (e.g., AniWikiTvGroupRepository)
        lookup_field: Field name to use for lookup (default: "id")
        array_fields: List fields to replace entirely (not merge)
        exclude_fields: Fields to exclude from update
        pre_save_validator: Optional validation function(model, model_update, repo)

    Optional Result Pattern:
        Add `_updated_result: dict = None` parameter to customize response.
        See: /docs/api/decorators.md#update_endpoint

    Example (sync):
        @router.put("/items/{item_id}", response_model=UpdateResponse)
        @update_endpoint(ItemRepository, array_fields=["tags"])
        def update_item(item_id: int, payload: ItemUpdate):
            pass

    Example (async):
        @router.put("/items/{item_id}", response_model=UpdateResponse)
        @update_endpoint(ItemRepository, array_fields=["tags"])
        async def update_item(item_id: int, payload: ItemUpdate):
            pass
    """
    def decorator(func: Callable):
        original_sig = inspect.signature(func)

        if inspect.iscoroutinefunction(func):
            # Async version
            @wraps(func)
            async def async_wrapper(*args, **kwargs):
                session = kwargs.get('session')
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

                update_model_fields(model, model_update, array_fields=array_fields, exclude_fields=exclude_fields)

                if pre_save_validator:
                    pre_save_validator(model, model_update, repo)

                await repo.save(model)

                result = {"item": model.to_dict()}

                return await _call_with_optional_result_async(func, original_sig, '_updated_result', result, args, kwargs)

            _hide_parameter_from_signature(func, '_updated_result', async_wrapper)
            return async_wrapper
        else:
            # Sync version
            @wraps(func)
            def sync_wrapper(*args, **kwargs):
                session = kwargs.get('session')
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

                update_model_fields(model, model_update, array_fields=array_fields, exclude_fields=exclude_fields)

                if pre_save_validator:
                    pre_save_validator(model, model_update, repo)

                repo.save(model)

                result = {"item": model.to_dict()}

                return _call_with_optional_result(func, original_sig, '_updated_result', result, args, kwargs)

            _hide_parameter_from_signature(func, '_updated_result', sync_wrapper)
            return sync_wrapper
    return decorator


def delete_endpoint(
    repository_class: type,
    lookup_field: str = "id",
):
    """Delete endpoint decorator with automatic fetching, deletion, and response generation.

    Supports both sync and async functions via runtime detection.

    Args:
        repository_class: Repository class (e.g., AssetItemRepository)
        lookup_field: Field name to use for lookup (default: "id")

    Optional Result Pattern:
        Add `_deleted_result: dict = None` parameter to customize response.
        See: /docs/api/decorators.md#delete_endpoint

    Example (sync):
        @router.delete("/items/{item_id}", response_model=DeleteResponse)
        @delete_endpoint(ItemRepository, lookup_field="id")
        def delete_item(item_id: int):
            pass

    Example (async):
        @router.delete("/items/{item_id}", response_model=DeleteResponse)
        @delete_endpoint(ItemRepository, lookup_field="id")
        async def delete_item(item_id: int):
            pass
    """
    def decorator(func: Callable):
        original_sig = inspect.signature(func)

        if inspect.iscoroutinefunction(func):
            # Async version
            @wraps(func)
            async def async_wrapper(*args, **kwargs):
                session = kwargs.get('session')
                repo, model = await _fetch_model_by_lookup_async(
                    repository_class, lookup_field, kwargs, original_sig, session
                )

                serialized = model.to_dict()

                await repo.remove(model)

                result = {
                    "item": serialized,
                    "_model": model,
                    "success": True,
                    "message": f"{repo.model.__name__} deleted successfully"
                }

                return await _call_with_optional_result_async(func, original_sig, '_deleted_result', result, args, kwargs)

            _hide_parameter_from_signature(func, '_deleted_result', async_wrapper)
            return async_wrapper
        else:
            # Sync version
            @wraps(func)
            def sync_wrapper(*args, **kwargs):
                session = kwargs.get('session')
                repo, model = _fetch_model_by_lookup(
                    repository_class, lookup_field, kwargs, original_sig, session
                )

                serialized = model.to_dict()

                repo.remove(model)

                result = {
                    "item": serialized,
                    "_model": model,
                    "success": True,
                    "message": f"{repo.model.__name__} deleted successfully"
                }

                return _call_with_optional_result(func, original_sig, '_deleted_result', result, args, kwargs)

            _hide_parameter_from_signature(func, '_deleted_result', sync_wrapper)
            return sync_wrapper
    return decorator


__all__ = [
    "list_endpoint",
    "read_endpoint",
    "create_endpoint",
    "update_endpoint",
    "delete_endpoint",
]
