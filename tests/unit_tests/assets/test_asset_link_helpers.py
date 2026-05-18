from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from fast_domain.assets.repositories.asset_link_helpers import (
    build_asset_link_filters,
    bulk_delete_asset_links_by_parent_ids,
    find_asset_link_by_parent_and_role,
    find_asset_link_map_by_parent_id,
    find_asset_link_map_by_parent_ids_and_role,
)


class _Column:
    def __init__(self, name: str):
        self.name = name

    def __eq__(self, other):
        return ("eq", self.name, other)

    def in_(self, values):
        return ("in", self.name, list(values))


class _BooleanColumn(_Column):
    def is_(self, value):
        return ("is", self.name, value)


class _Statement:
    def __init__(self, model):
        self.model = model
        self.filters = []

    def where(self, *filters):
        self.filters.extend(filters)
        return self


class _Model:
    parent_id = _Column("parent_id")
    asset_item_id = _Column("asset_item_id")
    role = _Column("role")
    is_deleted = _BooleanColumn("is_deleted")


class _Query:
    def __init__(self, rows):
        self.rows = rows
        self.filters = []
        self.deleted = False

    def filter(self, *filters):
        self.filters.extend(filters)
        return self

    def all(self):
        return list(self.rows)

    @property
    def rowcount(self):
        return len(self.rows)

    def delete(self, synchronize_session):
        self.deleted = True
        self.synchronize_session = synchronize_session
        return len(self.rows)


class _Session:
    def __init__(self, rows):
        self.rows = rows
        self.statements = []

    def execute(self, statement):
        self.statements.append(statement)
        return self

    def scalars(self):
        return self

    def all(self):
        return list(self.rows)

    @property
    def rowcount(self):
        return len(self.rows)


def test_build_asset_link_filters_uses_parent_asset_and_role_params():
    params = SimpleNamespace(parent_id=12, asset_item_id=34, role="thumbnail")

    filters = build_asset_link_filters(
        model=_Model,
        params=params,
        parent_param_name="parent_id",
        parent_column_name="parent_id",
    )

    assert filters == [
        ("eq", "parent_id", 12),
        ("eq", "asset_item_id", 34),
        ("eq", "role", "thumbnail"),
    ]


def test_find_asset_link_by_parent_and_role_delegates_to_repo_find_one():
    repo = Mock()
    repo.model = _Model
    repo.find_one.return_value = "link"

    result = find_asset_link_by_parent_and_role(
        repo,
        parent_column_name="parent_id",
        parent_id=7,
        role="cover",
        include_deleted=True,
    )

    assert result == "link"
    repo.find_one.assert_called_once_with(
        filters=[("eq", "parent_id", 7), ("eq", "role", "cover")],
        include_deleted=True,
    )


def test_find_asset_link_map_by_parent_id_excludes_deleted_by_default(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(
        "fast_domain.assets.repositories.asset_link_helpers.select",
        lambda model: _Statement(model),
    )
    rows = [
        SimpleNamespace(role="cover", id=1),
        SimpleNamespace(role="banner", id=2),
    ]
    session = _Session(rows)
    repo = SimpleNamespace(model=_Model, session=session)

    result = find_asset_link_map_by_parent_id(
        repo,
        parent_column_name="parent_id",
        parent_id=10,
    )

    assert result == {"cover": rows[0], "banner": rows[1]}
    assert ("eq", "parent_id", 10) in session.statements[0].filters
    assert ("is", "is_deleted", False) in session.statements[0].filters


def test_find_asset_link_map_by_parent_ids_and_role_returns_parent_map(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(
        "fast_domain.assets.repositories.asset_link_helpers.select",
        lambda model: _Statement(model),
    )
    rows = [
        SimpleNamespace(parent_id=10, role="cover"),
        SimpleNamespace(parent_id=11, role="cover"),
    ]
    session = _Session(rows)
    repo = SimpleNamespace(model=_Model, session=session)

    result = find_asset_link_map_by_parent_ids_and_role(
        repo,
        parent_column_name="parent_id",
        parent_ids=[10, 11],
        role="cover",
        include_deleted=True,
    )

    assert result == {10: rows[0], 11: rows[1]}
    assert ("in", "parent_id", [10, 11]) in session.statements[0].filters
    assert ("eq", "role", "cover") in session.statements[0].filters
    assert ("is", "is_deleted", False) not in session.statements[0].filters


def test_bulk_delete_asset_links_by_parent_ids_returns_zero_for_empty_input():
    session = _Session([])
    repo = SimpleNamespace(model=_Model, session=session)

    assert bulk_delete_asset_links_by_parent_ids(
        repo,
        parent_column_name="parent_id",
        parent_ids=[],
    ) == 0


def test_bulk_delete_asset_links_by_parent_ids_uses_delete_statement(
    monkeypatch: pytest.MonkeyPatch,
):
    session = _Session([SimpleNamespace(parent_id=10)])
    repo = SimpleNamespace(model=_Model, session=session)
    monkeypatch.setattr(
        "fast_domain.assets.repositories.asset_link_helpers.delete",
        lambda model: _Statement(model),
    )

    result = bulk_delete_asset_links_by_parent_ids(
        repo,
        parent_column_name="parent_id",
        parent_ids=[10],
    )

    assert result == 1
    assert ("in", "parent_id", [10]) in session.statements[0].filters
