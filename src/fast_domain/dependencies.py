"""Shared FastAPI helpers used by fast-domain endpoints and decorators."""

from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, List, Mapping

from fastapi import Query
from pydantic import BaseModel
from repom.database import get_reusable_async_session, get_reusable_sync_session
from repom.repositories import BaseRepository, create_repository_instance
from sqlalchemy.orm import Session

from fast_domain.exceptions import ValidationError

# Mirrors repom's BaseRepository.max_limit default so pagination_params rejects
# oversized pages with a 422 instead of letting repo.find() raise ValueError,
# which FastAPI would otherwise surface as an unhandled 500.
MAX_PAGE_SIZE = BaseRepository.max_limit


class _UseModelAllowlist:
    pass


_DEFAULT_ALLOWED_FIELDS = _UseModelAllowlist()


def update_model_fields(
    model: Any,
    update: BaseModel,
    array_fields: Iterable[str] | None = None,
    exclude_fields: Iterable[str] | None = None,
    *,
    allowed_fields: Iterable[str] | None | _UseModelAllowlist = _DEFAULT_ALLOWED_FIELDS,
) -> None:
    """Update a SQLAlchemy model instance from a Pydantic update object."""

    update_data = update.model_dump(exclude_unset=True)
    array_fields = set(array_fields or [])
    exclude_fields = set(exclude_fields or [])
    update_data = {
        field: value for field, value in update_data.items() if field not in exclude_fields
    }

    if allowed_fields is _DEFAULT_ALLOWED_FIELDS:
        allowed_fields = getattr(type(model), "updatable_fields", None)

    if allowed_fields is not None:
        rejected_fields = set(update_data) - set(allowed_fields)
        if rejected_fields:
            field_list = ", ".join(sorted(rejected_fields))
            raise ValidationError(f"Fields are not allowed to be updated: {field_list}")

    for field, value in update_data.items():
        setattr(model, field, value)


def pagination_params(
    offset: int = Query(0, ge=0, description="Offset for paginated results"),
    limit: int = Query(
        10,
        ge=1,
        le=MAX_PAGE_SIZE,
        description=f"Page size for paginated results (max: {MAX_PAGE_SIZE})",
    ),
) -> Dict[str, int]:
    """Return validated pagination parameters."""

    return {"offset": offset, "limit": limit}


def extract_params(
    local_vars: Mapping[str, Any],
    exclude_keys: Iterable[str] | None = None,
) -> Dict[str, Any]:
    """Extract dependency parameters from local scope."""

    default_exclude_keys = {"self", "cls", "params"}
    exclude = set(exclude_keys or [])
    exclude |= default_exclude_keys

    params = dict(local_vars)
    pagination = params.pop("pagination", {})
    params.update(pagination)

    for key in list(params.keys()):
        if key in exclude:
            del params[key]

    return params


def serialize_records(
    records: Iterable[Any],
    total: int | None = None,
    record_modifier: Callable[[Dict[str, Any], Any], None] | None = None,
) -> Dict[str, Any]:
    """Serialize repository records into the standard list response shape."""

    if not records:
        return {"total": total if total is not None else 0, "items": []}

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
) -> Dict[str, Any]:
    """Run ``repo.find()`` and return serialized list data."""

    if session is not None:
        repo = create_repository_instance(repository_class, session)
        return _find_and_serialize_with_repo(
            repo,
            filter_params,
            pagination,
            order_params,
            record_modifier=record_modifier,
            query_modifier=query_modifier,
            total=total,
            include_count=include_count,
        )

    with get_reusable_sync_session() as session:
        repo = create_repository_instance(repository_class, session)
        return _find_and_serialize_with_repo(
            repo,
            filter_params,
            pagination,
            order_params,
            record_modifier=record_modifier,
            query_modifier=query_modifier,
            total=total,
            include_count=include_count,
        )


def _find_and_serialize_with_repo(
    repo: Any,
    filter_params: Any,
    pagination: Dict[str, int],
    order_params: Dict[str, str | None],
    *,
    record_modifier: Callable[[Dict[str, Any], Any], None] | None = None,
    query_modifier: Callable[[Dict[str, Any], Any], None] | None = None,
    total: int | None = None,
    include_count: bool = False,
) -> Dict[str, Any]:
    query_params = {**pagination, **order_params}

    if query_modifier is not None:
        query_modifier(query_params, repo)

    if include_count and total is None:
        if "filters" in query_params or "include_deleted" in query_params:
            total = repo.count(
                params=filter_params,
                filters=query_params.get("filters"),
                include_deleted=query_params.get("include_deleted", False),
            )
        else:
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
    """Async version of ``find_and_serialize``."""

    if session is not None:
        repo = create_repository_instance(repository_class, session)
        return await _async_find_and_serialize_with_repo(
            repo,
            filter_params,
            pagination,
            order_params,
            record_modifier=record_modifier,
            query_modifier=query_modifier,
            total=total,
            include_count=include_count,
        )

    async with get_reusable_async_session() as session:
        repo = create_repository_instance(repository_class, session)
        return await _async_find_and_serialize_with_repo(
            repo,
            filter_params,
            pagination,
            order_params,
            record_modifier=record_modifier,
            query_modifier=query_modifier,
            total=total,
            include_count=include_count,
        )


async def _async_find_and_serialize_with_repo(
    repo: Any,
    filter_params: Any,
    pagination: Dict[str, int],
    order_params: Dict[str, str | None],
    *,
    record_modifier: Callable[[Dict[str, Any], Any], None] | None = None,
    query_modifier: Callable[[Dict[str, Any], Any], None] | None = None,
    total: int | None = None,
    include_count: bool = False,
) -> Dict[str, Any]:
    query_params = {**pagination, **order_params}

    if query_modifier is not None:
        query_modifier(query_params, repo)

    if include_count and total is None:
        if "filters" in query_params or "include_deleted" in query_params:
            total = await repo.count(
                params=filter_params,
                filters=query_params.get("filters"),
                include_deleted=query_params.get("include_deleted", False),
            )
        else:
            total = await repo.count_by_params(filter_params)

    records = await repo.find(params=filter_params, **query_params)
    return serialize_records(records, total, record_modifier)


__all__ = [
    "update_model_fields",
    "MAX_PAGE_SIZE",
    "pagination_params",
    "extract_params",
    "serialize_records",
    "find_and_serialize",
    "async_find_and_serialize",
]
