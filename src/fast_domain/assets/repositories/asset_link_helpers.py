"""Generic repository helpers for project-owned asset link rows."""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, select

from fast_domain.assets.services.asset_link_lifecycle import not_deleted_filter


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
    stmt = select(repo.model).where(
        getattr(repo.model, parent_column_name) == parent_id
    )
    if not include_deleted:
        stmt = stmt.where(not_deleted_filter(repo.model))
    return {row.role: row for row in repo.session.execute(stmt).scalars().all()}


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
    stmt = select(repo.model).where(
        parent_column.in_(parent_ids),
        repo.model.role == role,
    )
    if not include_deleted:
        stmt = stmt.where(not_deleted_filter(repo.model))
    return {
        getattr(row, parent_column_name): row
        for row in repo.session.execute(stmt).scalars().all()
    }


def bulk_delete_asset_links_by_parent_ids(
    repo: Any,
    *,
    parent_column_name: str,
    parent_ids: list[int],
) -> int:
    if not parent_ids:
        return 0
    result = repo.session.execute(
        delete(repo.model).where(getattr(repo.model, parent_column_name).in_(parent_ids))
    )
    return int(getattr(result, "rowcount", 0) or 0)
