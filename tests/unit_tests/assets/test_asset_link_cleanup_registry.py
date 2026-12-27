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


class _ThirdLinkModel:
    asset_item_id = _Column("asset_item_id")
    deleted_at = _Column("deleted_at")


def _next_rowcount(rowcounts):
    """Return the next programmed row count, or raise it when it is an error."""
    rowcount = rowcounts.pop(0)
    if isinstance(rowcount, Exception):
        raise rowcount
    return rowcount


class _SyncSession:
    def __init__(self, rowcounts):
        self.rowcounts = list(rowcounts)
        self.calls = []

    def repository_call(self, method, model, filters):
        self.calls.append((method, model, filters))
        return _next_rowcount(self.rowcounts)


class _AsyncSession:
    def __init__(self, rowcounts):
        self.rowcounts = list(rowcounts)
        self.calls = []

    async def repository_call(self, method, model, filters):
        self.calls.append((method, model, filters))
        return _next_rowcount(self.rowcounts)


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


def _three_model_registry() -> AssetLinkRegistry:
    registry = AssetLinkRegistry()
    registry.register(_LinkModel)
    registry.register(_CustomFkLinkModel, asset_fk="asset_id")
    registry.register(_ThirdLinkModel)
    return registry


def _dispatched(session) -> list[tuple[str, type]]:
    return [(method, model) for method, model, _filters in session.calls]


async def test_registry_async_soft_delete_dispatches_in_registration_order(
    monkeypatch: pytest.MonkeyPatch,
):
    registry = _three_model_registry()
    session = _AsyncSession([4, 0, 1])
    monkeypatch.setattr(
        "fast_domain.assets.cleanup.AsyncBaseRepository", _AsyncRepository
    )

    count = await registry.async_soft_delete_for_assets(session, [10, 11, 10])

    assert count == 5
    assert session.calls == [
        ("bulk_delete", _LinkModel, [("in", "asset_item_id", [10, 11])]),
        ("bulk_delete", _CustomFkLinkModel, [("in", "asset_id", [10, 11])]),
        ("bulk_delete", _ThirdLinkModel, [("in", "asset_item_id", [10, 11])]),
    ]


@pytest.mark.parametrize(
    ("operation", "method"),
    [
        ("soft_delete_for_assets", "bulk_delete"),
        ("purge_for_assets", "bulk_permanent_delete"),
    ],
)
def test_registry_dispatch_stops_at_the_first_failing_model(
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
    method: str,
):
    registry = _three_model_registry()
    session = _SyncSession([2, RuntimeError("delete failed"), 4])
    monkeypatch.setattr("fast_domain.assets.cleanup.BaseRepository", _SyncRepository)

    with pytest.raises(RuntimeError, match="delete failed"):
        getattr(registry, operation)(session, [10])

    assert _dispatched(session) == [(method, _LinkModel), (method, _CustomFkLinkModel)]


async def test_registry_async_dispatch_stops_at_the_first_failing_model(
    monkeypatch: pytest.MonkeyPatch,
):
    registry = _three_model_registry()
    session = _AsyncSession([2, RuntimeError("delete failed"), 4])
    monkeypatch.setattr(
        "fast_domain.assets.cleanup.AsyncBaseRepository", _AsyncRepository
    )

    with pytest.raises(RuntimeError, match="delete failed"):
        await registry.async_soft_delete_for_assets(session, [10])

    assert _dispatched(session) == [
        ("bulk_delete", _LinkModel),
        ("bulk_delete", _CustomFkLinkModel),
    ]


async def test_registry_accepts_asset_ids_from_a_generator(
    monkeypatch: pytest.MonkeyPatch,
):
    registry = AssetLinkRegistry()
    registry.register(_LinkModel)
    registry.register(_CustomFkLinkModel, asset_fk="asset_id")
    monkeypatch.setattr("fast_domain.assets.cleanup.BaseRepository", _SyncRepository)
    monkeypatch.setattr(
        "fast_domain.assets.cleanup.AsyncBaseRepository", _AsyncRepository
    )
    expected_filters = [
        [("in", "asset_item_id", [11, 10])],
        [("in", "asset_id", [11, 10])],
    ]

    soft_delete_session = _SyncSession([1, 1])
    purge_session = _SyncSession([1, 1])
    async_session = _AsyncSession([1, 1])

    assert registry.soft_delete_for_assets(
        soft_delete_session, (asset_id for asset_id in [11, 10, 11])
    ) == 2
    assert registry.purge_for_assets(
        purge_session, (asset_id for asset_id in [11, 10, 11])
    ) == 2
    assert await registry.async_soft_delete_for_assets(
        async_session, (asset_id for asset_id in [11, 10, 11])
    ) == 2

    for session in (soft_delete_session, purge_session, async_session):
        assert [filters for _method, _model, filters in session.calls] == expected_filters


async def test_registry_builds_one_repository_per_model_on_the_given_session(
    monkeypatch: pytest.MonkeyPatch,
):
    built = []

    class _RecordingSyncRepository(_SyncRepository):
        def __init__(self, model, *, session):
            built.append(("sync", model, session))
            super().__init__(model, session=session)

    class _RecordingAsyncRepository(_AsyncRepository):
        def __init__(self, model, *, session):
            built.append(("async", model, session))
            super().__init__(model, session=session)

    registry = AssetLinkRegistry()
    registry.register(_LinkModel)
    registry.register(_CustomFkLinkModel, asset_fk="asset_id")
    monkeypatch.setattr(
        "fast_domain.assets.cleanup.BaseRepository", _RecordingSyncRepository
    )
    monkeypatch.setattr(
        "fast_domain.assets.cleanup.AsyncBaseRepository", _RecordingAsyncRepository
    )
    soft_delete_session = _SyncSession([1, 1])
    purge_session = _SyncSession([1, 1])
    async_session = _AsyncSession([1, 1])

    registry.soft_delete_for_assets(soft_delete_session, [10])
    registry.purge_for_assets(purge_session, [10])
    await registry.async_soft_delete_for_assets(async_session, [10])

    assert built == [
        ("sync", _LinkModel, soft_delete_session),
        ("sync", _CustomFkLinkModel, soft_delete_session),
        ("sync", _LinkModel, purge_session),
        ("sync", _CustomFkLinkModel, purge_session),
        ("async", _LinkModel, async_session),
        ("async", _CustomFkLinkModel, async_session),
    ]


def test_registry_fails_on_an_unknown_asset_fk_when_that_model_is_reached(
    monkeypatch: pytest.MonkeyPatch,
):
    registry = AssetLinkRegistry()
    registry.register(_LinkModel)
    registry.register(_CustomFkLinkModel, asset_fk="missing_column")
    registry.register(_ThirdLinkModel)
    session = _SyncSession([2, 3])
    monkeypatch.setattr("fast_domain.assets.cleanup.BaseRepository", _SyncRepository)

    # How it works today, not a requirement: register() does not check
    # asset_fk, so a wrong name fails at dispatch, after the models before it.
    assert registry.soft_delete_for_assets(session, []) == 0
    with pytest.raises(AttributeError, match="missing_column"):
        registry.soft_delete_for_assets(session, [10])

    assert _dispatched(session) == [("bulk_delete", _LinkModel)]


class _TracedSyncRepository(_SyncRepository):
    """Sync repository stand-in that also records when it is built."""

    def __init__(self, model, *, session):
        session.calls.append(("build", model, None))
        super().__init__(model, session=session)


class _TracedAsyncRepository(_AsyncRepository):
    """Async repository stand-in that also records when it is built."""

    def __init__(self, model, *, session):
        session.calls.append(("build", model, None))
        super().__init__(model, session=session)


def _one_model_at_a_time(method: str) -> list[tuple[str, type]]:
    return [
        ("build", _LinkModel),
        (method, _LinkModel),
        ("build", _CustomFkLinkModel),
        (method, _CustomFkLinkModel),
        ("build", _ThirdLinkModel),
        (method, _ThirdLinkModel),
    ]


@pytest.mark.parametrize(
    ("operation", "method"),
    [
        ("soft_delete_for_assets", "bulk_delete"),
        ("purge_for_assets", "bulk_permanent_delete"),
    ],
)
def test_registry_finishes_one_model_before_preparing_the_next(
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
    method: str,
):
    registry = _three_model_registry()
    session = _SyncSession([1, 1, 1])
    monkeypatch.setattr(
        "fast_domain.assets.cleanup.BaseRepository", _TracedSyncRepository
    )

    assert getattr(registry, operation)(session, [10]) == 3

    assert _dispatched(session) == _one_model_at_a_time(method)


async def test_registry_async_finishes_one_model_before_preparing_the_next(
    monkeypatch: pytest.MonkeyPatch,
):
    registry = _three_model_registry()
    session = _AsyncSession([1, 1, 1])
    monkeypatch.setattr(
        "fast_domain.assets.cleanup.AsyncBaseRepository", _TracedAsyncRepository
    )

    assert await registry.async_soft_delete_for_assets(session, [10]) == 3

    assert _dispatched(session) == _one_model_at_a_time("bulk_delete")


def test_registry_visits_a_model_registered_during_the_dispatch(
    monkeypatch: pytest.MonkeyPatch,
):
    registry = AssetLinkRegistry()
    registry.register(_LinkModel)
    registry.register(_CustomFkLinkModel, asset_fk="asset_id")

    class _RegisteringRepository(_SyncRepository):
        def bulk_delete(self, *, filters):
            if self.model is _LinkModel:
                registry.register(_ThirdLinkModel)
            return super().bulk_delete(filters=filters)

    session = _SyncSession([1, 2, 4])
    monkeypatch.setattr(
        "fast_domain.assets.cleanup.BaseRepository", _RegisteringRepository
    )

    # How it works today, not a requirement: the dispatch walks the live list
    # of registrations, so a model added while it runs is still visited.
    assert registry.soft_delete_for_assets(session, [10]) == 7
    assert _dispatched(session) == [
        ("bulk_delete", _LinkModel),
        ("bulk_delete", _CustomFkLinkModel),
        ("bulk_delete", _ThirdLinkModel),
    ]
