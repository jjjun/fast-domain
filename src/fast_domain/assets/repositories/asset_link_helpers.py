"""Generic repository helpers for project-owned asset link rows."""

from __future__ import annotations

from typing import Any


def build_asset_link_filters(
    *,
    model: type[Any],
    params: Any | None,
    parent_param_name: str,
    parent_column_name: str,
) -> list[Any]:
    filters: list[Any] = []
    if params is None:
        return filters

    parent_id = getattr(params, parent_param_name, None)
    if parent_id is not None:
        filters.append(getattr(model, parent_column_name) == parent_id)
    asset_item_id = getattr(params, "asset_item_id", None)
    if asset_item_id is not None:
        filters.append(model.asset_item_id == asset_item_id)
    role = getattr(params, "role", None)
    if role is not None:
        filters.append(model.role == role)
    return filters


def find_asset_link_by_parent_and_role(
    repo: Any,
    *,
    parent_column_name: str,
    parent_id: int,
    role: Any,
    include_deleted: bool = False,
) -> Any | None:
    filters = [
        getattr(repo.model, parent_column_name) == parent_id,
        repo.model.role == role,
    ]
    return repo.find_one(filters=filters, include_deleted=include_deleted)


def find_asset_link_map_by_parent_id(
    repo: Any,
    *,
    parent_column_name: str,
    parent_id: int,
    include_deleted: bool = False,
) -> dict[Any, Any]:
    query = repo.session.query(repo.model).filter(
        getattr(repo.model, parent_column_name) == parent_id
    )
    if not include_deleted:
        query = _filter_not_deleted(query, repo.model)
    return {row.role: row for row in query.all()}


def find_asset_link_map_by_parent_ids_and_role(
    repo: Any,
    *,
    parent_column_name: str,
    parent_ids: list[int],
    role: Any,
    include_deleted: bool = False,
) -> dict[int, Any]:
    if not parent_ids:
        return {}

    parent_column = getattr(repo.model, parent_column_name)
    query = repo.session.query(repo.model).filter(
        parent_column.in_(parent_ids),
        repo.model.role == role,
    )
    if not include_deleted:
        query = _filter_not_deleted(query, repo.model)
    return {getattr(row, parent_column_name): row for row in query.all()}


def bulk_delete_asset_links_by_parent_ids(
    repo: Any,
    *,
    parent_column_name: str,
    parent_ids: list[int],
) -> int:
    if not parent_ids:
        return 0
    return (
        repo.session.query(repo.model)
        .filter(getattr(repo.model, parent_column_name).in_(parent_ids))
        .delete(synchronize_session=False)
    )


def _filter_not_deleted(query: Any, model: type[Any]) -> Any:
    is_deleted = getattr(model, "is_deleted", None)
    if is_deleted is not None:
        return query.filter(is_deleted.is_(False))

    deleted_at = getattr(model, "deleted_at", None)
    if deleted_at is not None:
        return query.filter(deleted_at.is_(None))

    return query
