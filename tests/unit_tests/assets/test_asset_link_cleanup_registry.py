from __future__ import annotations

import pytest

from fast_domain.assets.cleanup import AssetLinkRegistry, asset_link_registry


class _Column:
    def __init__(self, name: str):
        self.name = name

    def in_(self, values):
        return ("in", self.name, values)


class _LinkModel:
    asset_item_id = _Column("asset_item_id")
    deleted_at = _Column("deleted_at")


class _CustomFkLinkModel:
    asset_id = _Column("asset_id")
    deleted_at = _Column("deleted_at")


class _SyncSession:
    def __init__(self, rowcounts):
        self.rowcounts = list(rowcounts)
        self.calls = []

    def repository_call(self, method, model, filters):
        self.calls.append((method, model, filters))
        return self.rowcounts.pop(0)


class _AsyncSession:
    def __init__(self, rowcounts):
        self.rowcounts = list(rowcounts)
        self.calls = []

    async def repository_call(self, method, model, filters):
        self.calls.append((method, model, filters))
        return self.rowcounts.pop(0)


class _SyncRepository:
    def __init__(self, model, *, session):
        self.model = model
        self.session = session

    def bulk_delete(self, *, filters):
        return self.session.repository_call("bulk_delete", self.model, filters)

    def bulk_permanent_delete(self, *, filters):
        return self.session.repository_call(
            "bulk_permanent_delete", self.model, filters
        )


class _AsyncRepository:
    def __init__(self, model, *, session):
        self.model = model
        self.session = session

    async def bulk_delete(self, *, filters):
        return await self.session.repository_call("bulk_delete", self.model, filters)

    async def bulk_permanent_delete(self, *, filters):
        return await self.session.repository_call(
            "bulk_permanent_delete", self.model, filters
        )


def test_registry_registers_models_and_soft_deletes_with_bulk_delete(
    monkeypatch: pytest.MonkeyPatch,
):
    registry = AssetLinkRegistry()
    registry.register(_LinkModel)
    session = _SyncSession([2])
    monkeypatch.setattr("fast_domain.assets.cleanup.BaseRepository", _SyncRepository)

    count = registry.soft_delete_for_asset(session, 10)

    assert count == 2
    assert session.calls == [
        ("bulk_delete", _LinkModel, [("in", "asset_item_id", [10])])
    ]


def test_registry_rejects_models_without_deleted_at():
    registry = AssetLinkRegistry()
    model = type("BooleanSoftDeleteLink", (), {"asset_item_id": _Column("asset_item_id")})
    with pytest.raises(AttributeError, match="must define deleted_at"):
        registry.register(model)


def test_registry_purges_registered_models_with_bulk_permanent_delete(
    monkeypatch: pytest.MonkeyPatch,
):
    registry = AssetLinkRegistry()
    registry.register(_LinkModel)
    registry.register(_CustomFkLinkModel, asset_fk="asset_id")
    session = _SyncSession([2, 3])
    monkeypatch.setattr("fast_domain.assets.cleanup.BaseRepository", _SyncRepository)

    count = registry.purge_for_asset(session, 10)

    assert count == 5
    assert session.calls == [
        ("bulk_permanent_delete", _LinkModel, [("in", "asset_item_id", [10])]),
        ("bulk_permanent_delete", _CustomFkLinkModel, [("in", "asset_id", [10])]),
    ]


def test_registry_soft_deletes_multiple_assets_with_one_repository_call_per_model(
    monkeypatch: pytest.MonkeyPatch,
):
    registry = AssetLinkRegistry()
    registry.register(_LinkModel)
    registry.register(_CustomFkLinkModel, asset_fk="asset_id")
    session = _SyncSession([2, 3])
    monkeypatch.setattr("fast_domain.assets.cleanup.BaseRepository", _SyncRepository)

    count = registry.soft_delete_for_assets(session, [10, 11, 10])

    assert count == 5
    assert session.calls == [
        ("bulk_delete", _LinkModel, [("in", "asset_item_id", [10, 11])]),
        ("bulk_delete", _CustomFkLinkModel, [("in", "asset_id", [10, 11])]),
    ]


def test_registry_purges_multiple_assets_with_one_repository_call_per_model(
    monkeypatch: pytest.MonkeyPatch,
):
    registry = AssetLinkRegistry()
    registry.register(_LinkModel)
    registry.register(_CustomFkLinkModel, asset_fk="asset_id")
    session = _SyncSession([2, 3])
    monkeypatch.setattr("fast_domain.assets.cleanup.BaseRepository", _SyncRepository)

    count = registry.purge_for_assets(session, [10, 11, 10])

    assert count == 5
    assert session.calls == [
        (
            "bulk_permanent_delete",
            _LinkModel,
            [("in", "asset_item_id", [10, 11])],
        ),
        (
            "bulk_permanent_delete",
            _CustomFkLinkModel,
            [("in", "asset_id", [10, 11])],
        ),
    ]


async def test_registry_async_soft_delete_uses_async_repository(
    monkeypatch: pytest.MonkeyPatch,
):
    registry = AssetLinkRegistry()
    registry.register(_LinkModel)
    session = _AsyncSession([4])
    monkeypatch.setattr(
        "fast_domain.assets.cleanup.AsyncBaseRepository", _AsyncRepository
    )

    count = await registry.async_soft_delete_for_asset(session, 10)

    assert count == 4
    assert session.calls == [
        ("bulk_delete", _LinkModel, [("in", "asset_item_id", [10])])
    ]


async def test_registry_async_soft_deletes_multiple_assets(
    monkeypatch: pytest.MonkeyPatch,
):
    registry = AssetLinkRegistry()
    registry.register(_LinkModel)
    session = _AsyncSession([4])
    monkeypatch.setattr(
        "fast_domain.assets.cleanup.AsyncBaseRepository", _AsyncRepository
    )

    count = await registry.async_soft_delete_for_assets(session, [10, 11, 10])

    assert count == 4
    assert session.calls == [
        ("bulk_delete", _LinkModel, [("in", "asset_item_id", [10, 11])])
    ]


def test_registry_empty_dispatch_returns_zero():
    registry = AssetLinkRegistry()
    session = _SyncSession([])

    assert registry.soft_delete_for_asset(session, 10) == 0
    assert registry.purge_for_asset(session, 10) == 0
    assert session.calls == []


async def test_registry_empty_asset_ids_return_zero_without_dispatch():
    registry = AssetLinkRegistry()
    registry.register(_LinkModel)
    sync_session = _SyncSession([])
    async_session = _AsyncSession([])

    assert registry.soft_delete_for_assets(sync_session, []) == 0
    assert registry.purge_for_assets(sync_session, []) == 0
    assert await registry.async_soft_delete_for_assets(async_session, []) == 0
    assert sync_session.calls == []
    assert async_session.calls == []


def test_default_asset_link_registry_is_available():
    assert isinstance(asset_link_registry, AssetLinkRegistry)
