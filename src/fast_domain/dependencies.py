"""Fast-domain's shared FastAPI dependencies for CRUD endpoints.

This module exposes pagination/order query helpers, shared response schemas, and
repository utilities that our CRUD decorators rely on when wiring endpoints. It
uses repom's session managers (``get_db_session``/``_db_manager``) to build
repositories for both Pattern A/B implementations and to serialize results in a
consistent shape for list/read/create/update/delete handlers.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, List, Mapping, Type, get_args

from fastapi import Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

# Import db session utilities
from repom.database import get_db_session, get_async_db_session, _db_manager

# Import response models from schemas
from fast_domain.schemas import (
    ListResponse,
    ItemResponse,
    CreateResponse,
    UpdateResponse,
    DeleteResponse,
)


def get_model_from_repository_class(repository_class: type) -> Type:
    """Extract model class from BaseRepository Generic type.

    Supports both Pattern A (no __init__) and Pattern B (explicit __init__).

    Args:
        repository_class: Repository class (e.g., ItemRepository)

    Returns:
        Model class extracted from Generic[Model]

    Example:
        >>> class ItemRepository(BaseRepository[Item]):
        ...     pass  # Pattern A
        >>> model = get_model_from_repository_class(ItemRepository)
        >>> # model = Item
    """
    if hasattr(repository_class, '__orig_bases__'):
        for base in repository_class.__orig_bases__:
            args = get_args(base)
            if args:
                return args[0]
    raise TypeError(f"Could not extract model from {repository_class.__name__}")


def is_pattern_a_repository(repository_class: type) -> bool:
    """Check if repository uses Pattern A (no custom __init__).

    Pattern A: __init__ is not overridden, uses Generic[Model] inference
    Pattern B: __init__ is explicitly defined with session parameter

    Args:
        repository_class: Repository class to check

    Returns:
        True if Pattern A, False if Pattern B
    """
    # Pattern B の場合、__init__ がサブクラスで定義されている
    # Pattern A の場合、__init__ は親クラス (BaseRepository) のものをそのまま使う
    init_method = repository_class.__init__
    # BaseRepository の __init__ と同じなら Pattern A
    from repom.base_repository import BaseRepository
    return init_method is BaseRepository.__init__


def create_repository_instance(repository_class: type, session):
    """Create repository instance supporting both Pattern A and B.

    Pattern A: repository_class(model, session)
    Pattern B: repository_class(session=session)

    Args:
        repository_class: Repository class
        session: Database session

    Returns:
        Repository instance
    """
    if is_pattern_a_repository(repository_class):
        # Pattern A: model を Generic から取得
        model = get_model_from_repository_class(repository_class)
        return repository_class(model, session)
    else:
        # Pattern B: session のみを渡す
        return repository_class(session=session)


def update_model_fields(
    model: Any,
    update: BaseModel,
    array_fields: Iterable[str] | None = None,
    exclude_fields: Iterable[str] | None = None,
) -> None:
    """Update a SQLAlchemy model instance from a Pydantic update object."""

    update_data = update.model_dump(exclude_unset=True)
    array_fields = set(array_fields or [])
    exclude_fields = set(exclude_fields or [])

    for field, value in update_data.items():
        if field in exclude_fields:
            continue

        if field in array_fields and value is not None:
            setattr(model, field, value)
        else:
            setattr(model, field, value)


def pagination_params(
    offset: int = Query(0, ge=0, description="取得するデータの開始位置"),
    limit: int = Query(10, ge=1, description="取得するデータの件数"),
) -> Dict[str, int]:
    """Return validated pagination parameters."""

    return {"offset": offset, "limit": limit}


def order_by_params(
    order_by: str = Query(None, description="ソート条件 (侁E id:asc, created_at:desc)"),
) -> Dict[str, str | None]:
    """Parse and return an ``order_by`` query parameter."""

    return {"order_by": order_by}


def extract_params(local_vars: Mapping[str, Any], exclude_keys: Iterable[str] | None = None) -> Dict[str, Any]:
    """Extract dependency parameters from the surrounding local scope."""

    default_exclude_keys = {"self", "cls", "params"}
    if exclude_keys is None:
        exclude_keys = set()
    else:
        exclude_keys = set(exclude_keys)
    exclude_keys |= default_exclude_keys

    params = dict(local_vars)
    pagination = params.pop("pagination", {})
    params.update(pagination)

    for key in list(params.keys()):
        if key in exclude_keys:
            del params[key]

    return params


def serialize_records(
    records: Iterable[Any],
    total: int | None = None,
    record_modifier: Callable[[Dict[str, Any], Any], None] | None = None,
) -> Dict[str, Any]:
    """Serialize SQLAlchemy result rows to dictionaries."""

    if not records:
        return {"total": 0, "items": []}

    items: List[Dict[str, Any]] = []
    for record in records:
        if hasattr(record, "to_dict"):
            data = record.to_dict()
        else:
            data = dict(record)

        if record_modifier is not None:
            record_modifier(data, record)

        items.append(data)

    return {"total": total, "items": items}


def find_and_serialize(
    repository_class: type,
    filter_params: Any,
    pagination: Dict[str, int],
    order_params: Dict[str, str | None],
    record_modifier: Callable[[Dict[str, Any], Any], None] | None = None,
    query_modifier: Callable[[Dict[str, Any], Any], None] | None = None,
    total: int | None = None,
    include_count: bool = False,
    session: Session | None = None,
    is_async: bool = False,
) -> Dict[str, Any]:
    """Execute a repository find operation and serialize the results (sync version).

    This is a convenience helper to reduce boilerplate in API route handlers that
    follow the common pattern of:
    1. Instantiate a repository
    2. Merge pagination and order parameters
    3. Call repo.find() with filter params
    4. Serialize and return results

    Args:
        repository_class: The repository class to instantiate (e.g., VoiceScriptLineLogRepository)
        filter_params: Filter parameters to pass to the repository's find method
        pagination: Dictionary with 'offset' and 'limit' keys from pagination_params dependency
        order_params: Dictionary with 'order_by' key from order_by_params dependency
        record_modifier: Optional function to modify each record's dictionary before returning
        query_modifier: Optional function to modify query_params (pagination, order_params) before query execution
        total: Optional total count to include in response (if not provided, will be None)
        include_count: If True, automatically calls repo.count_by_params() to get total count
        session: Optional SQLAlchemy session to use (e.g., request-scoped or test override)
        is_async: Deprecated parameter (ignored). Use async_find_and_serialize for async operations.

    Returns:
        Dictionary with 'items' and 'total' keys suitable for ListResponse

    Example:
        @router.get("/voice_script_line_logs", response_model=ListResponse)
        def read_voice_script_line_logs(
            pagination: dict = Depends(pagination_params),
            order_params: dict = Depends(order_by_params),
            filter_params: VoiceScriptLineLogFilterParams = Depends(voice_script_line_log_filter_params),
        ):
            return find_and_serialize(
                VoiceScriptLineLogRepository,
                filter_params,
                pagination,
                order_params,
            )

        # With automatic count
        @router.get("/ani_video/items", response_model=ListResponse)
        def read_ani_video_items(
            pagination: dict = Depends(pagination_params),
            order_params: dict = Depends(order_by_params),
            filter_params: AniVideoItemFilterParams = Depends(),
        ):
            return find_and_serialize(
                AniVideoItemRepository,
                filter_params,
                pagination,
                order_params,
                include_count=True,
            )
    """
    if session is not None:
        repo = create_repository_instance(repository_class, session)
    else:
        with _db_manager.get_sync_session() as session:
            repo = create_repository_instance(repository_class, session)
    query_params = {**pagination, **order_params}

    # Apply query modifier before executing the query
    if query_modifier is not None:
        query_modifier(query_params, repo)

    # Automatically get count if requested and not provided
    if include_count and total is None:
        total = repo.count_by_params(filter_params)

    records = repo.find(params=filter_params, **query_params)
    return serialize_records(records, total, record_modifier)


async def async_find_and_serialize(
    repository_class: type,
    filter_params: Any,
    pagination: Dict[str, int],
    order_params: Dict[str, str | None],
    record_modifier: Callable[[Dict[str, Any], Any], None] | None = None,
    query_modifier: Callable[[Dict[str, Any], Any], None] | None = None,
    total: int | None = None,
    include_count: bool = False,
    session: Session | None = None,
) -> Dict[str, Any]:
    """Execute a repository find operation and serialize the results (async version).

    Same as find_and_serialize but uses await for async repository methods.

    Args:
        repository_class: The async repository class to instantiate
        filter_params: Filter parameters to pass to the repository's find method
        pagination: Dictionary with 'offset' and 'limit' keys from pagination_params dependency
        order_params: Dictionary with 'order_by' key from order_by_params dependency
        record_modifier: Optional function to modify each record's dictionary before returning
        query_modifier: Optional function to modify query_params before query execution
        total: Optional total count to include in response
        include_count: If True, automatically calls repo.count_by_params() to get total count
        session: Optional AsyncSession to use

    Returns:
        Dictionary with 'items' and 'total' keys suitable for ListResponse

    Example:
        @router.get("/voice_script_line_logs", response_model=ListResponse)
        async def read_voice_script_line_logs(
            pagination: dict = Depends(pagination_params),
            order_params: dict = Depends(order_by_params),
            filter_params: VoiceScriptLineLogFilterParams = Depends(voice_script_line_log_filter_params),
        ):
            return await async_find_and_serialize(
                VoiceScriptLineLogRepository,
                filter_params,
                pagination,
                order_params,
            )
    """
    if session is not None:
        repo = create_repository_instance(repository_class, session)
    else:
        # Use _db_manager for async context manager
        async with _db_manager.get_async_session() as session:
            repo = create_repository_instance(repository_class, session)
    query_params = {**pagination, **order_params}

    # Apply query modifier before executing the query
    if query_modifier is not None:
        query_modifier(query_params, repo)

    # Automatically get count if requested and not provided
    if include_count and total is None:
        total = await repo.count_by_params(filter_params)

    records = await repo.find(params=filter_params, **query_params)
    return serialize_records(records, total, record_modifier)


__all__ = [
    "ListResponse",
    "ItemResponse",
    "CreateResponse",
    "UpdateResponse",
    "DeleteResponse",
    "update_model_fields",
    "pagination_params",
    "order_by_params",
    "extract_params",
    "serialize_records",
    "find_and_serialize",
    "async_find_and_serialize",
]
