from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

import pytest

from fast_domain.assets.cleanup import AssetLinkRegistry, asset_link_registry


class _Column:
    def __init__(self, name: str):
        self.name = name

    def __eq__(self, other):
        return ("eq", self.name, other)

    def is_(self, other):
        return ("is", self.name, other)


class _ValuesStatement:
    def __init__(self, model):
        self.model = model
        self.filters = []
        self.values_payload = None

    def where(self, *filters):
        self.filters.extend(filters)
        return self

    def values(self, **values):
        self.values_payload = values
        return self


class _DeleteStatement:
    def __init__(self, model):
        self.model = model
        self.filters = []

    def where(self, *filters):
        self.filters.extend(filters)
        return self


class _LinkModel:
    asset_item_id = _Column("asset_item_id")
    deleted_at = _Column("deleted_at")


class _CustomFkLinkModel:
    asset_id = _Column("asset_id")
    deleted_at = _Column("deleted_at")


class _BooleanSoftDeleteLinkModel:
    asset_item_id = _Column("asset_item_id")
    is_deleted = _Column("is_deleted")


class _SyncSession:
    def __init__(self, rowcounts):
        self.rowcounts = list(rowcounts)
        self.statements = []
        self.flushed = False

    def execute(self, statement):
        self.statements.append(statement)
        return SimpleNamespace(rowcount=self.rowcounts.pop(0))

    def flush(self):
        self.flushed = True


class _AsyncSession:
    def __init__(self, rowcounts):
        self.rowcounts = list(rowcounts)
        self.statements = []
        self.flushed = False

    async def execute(self, statement):
        self.statements.append(statement)
        return SimpleNamespace(rowcount=self.rowcounts.pop(0))

    async def flush(self):
        self.flushed = True


def test_registry_registers_models_and_soft_deletes_with_bulk_update(
    monkeypatch: pytest.MonkeyPatch,
):
    registry = AssetLinkRegistry()
    registry.register(_LinkModel)
    session = _SyncSession([2])
    monkeypatch.setattr(
        "fast_domain.assets.cleanup.update",
        lambda model: _ValuesStatement(model),
    )

    count = registry.soft_delete_for_asset(session, 10)

    assert count == 2
    assert session.flushed is True
    assert session.statements[0].model is _LinkModel
    assert ("eq", "asset_item_id", 10) in session.statements[0].filters
    assert ("is", "deleted_at", None) in session.statements[0].filters
    assert "deleted_at" in session.statements[0].values_payload
    assert isinstance(session.statements[0].values_payload["deleted_at"], datetime)


def test_registry_soft_delete_supports_boolean_soft_delete_column(
    monkeypatch: pytest.MonkeyPatch,
):
    registry = AssetLinkRegistry()
    registry.register(_BooleanSoftDeleteLinkModel)
    session = _SyncSession([1])
    monkeypatch.setattr(
        "fast_domain.assets.cleanup.update",
        lambda model: _ValuesStatement(model),
    )

    count = registry.soft_delete_for_asset(session, 10)

    assert count == 1
    assert ("is", "is_deleted", False) in session.statements[0].filters
    assert session.statements[0].values_payload == {"is_deleted": True}


def test_registry_purges_registered_models_with_bulk_delete(monkeypatch: pytest.MonkeyPatch):
    registry = AssetLinkRegistry()
    registry.register(_LinkModel)
    registry.register(_CustomFkLinkModel, asset_fk="asset_id")
    session = _SyncSession([2, 3])
    monkeypatch.setattr(
        "fast_domain.assets.cleanup.delete",
        lambda model: _DeleteStatement(model),
    )

    count = registry.purge_for_asset(session, 10)

    assert count == 5
    assert session.flushed is True
    assert session.statements[0].model is _LinkModel
    assert ("eq", "asset_item_id", 10) in session.statements[0].filters
    assert session.statements[1].model is _CustomFkLinkModel
    assert ("eq", "asset_id", 10) in session.statements[1].filters


async def test_registry_async_soft_delete_uses_async_session(
    monkeypatch: pytest.MonkeyPatch,
):
    registry = AssetLinkRegistry()
    registry.register(_LinkModel)
    session = _AsyncSession([4])
    monkeypatch.setattr(
        "fast_domain.assets.cleanup.update",
        lambda model: _ValuesStatement(model),
    )

    count = await registry.async_soft_delete_for_asset(session, 10)

    assert count == 4
    assert session.flushed is True
    assert session.statements[0].model is _LinkModel


def test_registry_empty_dispatch_returns_zero():
    registry = AssetLinkRegistry()
    session = _SyncSession([])

    assert registry.soft_delete_for_asset(session, 10) == 0
    assert registry.purge_for_asset(session, 10) == 0
    assert session.flushed is False


def test_default_asset_link_registry_is_available():
    assert isinstance(asset_link_registry, AssetLinkRegistry)
