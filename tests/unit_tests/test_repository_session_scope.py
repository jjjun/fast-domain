import inspect
from contextlib import contextmanager
from unittest.mock import Mock

import pytest

from fast_domain.dependencies import async_find_and_serialize, find_and_serialize
from fast_domain.endpoints.base import (
    _fetch_model_by_lookup,
    _fetch_model_by_lookup_async,
)


class _Record:
    def to_dict(self):
        return {"id": 1}


class _SyncRepository:
    model = type("Task", (), {})

    def __init__(self, session):
        self.session = session

    def count_by_params(self, filter_params):
        assert self.session.active is True
        return 1

    def find(self, params, **query_params):
        assert self.session.active is True
        return [_Record()]

    def get_by(self, field, value, *, single):
        assert self.session.active is True
        return _Record()


class _AsyncRepository(_SyncRepository):
    async def count_by_params(self, filter_params):
        assert self.session.active is True
        return 1

    async def find(self, params, **query_params):
        assert self.session.active is True
        return [_Record()]

    async def get_by(self, field, value, *, single):
        assert self.session.active is True
        return _Record()


class _ManagedSession:
    active = False


class _AsyncSessionContext:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        self.session.active = True
        return self.session

    async def __aexit__(self, exc_type, exc, traceback):
        self.session.active = False


def _repo_factory(repository_class, session):
    return repository_class(session)


@contextmanager
def _sync_session_context(session):
    session.active = True
    try:
        yield session
    finally:
        session.active = False


def test_find_and_serialize_queries_inside_managed_session(monkeypatch):
    session = _ManagedSession()
    db_manager = Mock()
    db_manager.get_sync_session.return_value = _sync_session_context(session)
    monkeypatch.setattr("fast_domain.dependencies._db_manager", db_manager)
    monkeypatch.setattr(
        "fast_domain.dependencies.create_repository_instance", _repo_factory
    )

    result = find_and_serialize(
        _SyncRepository,
        filter_params={},
        pagination={"offset": 0, "limit": 10},
        order_params={"order_by": None},
        include_count=True,
    )

    assert result == {"total": 1, "items": [{"id": 1}]}
    assert session.active is False


@pytest.mark.asyncio
async def test_async_find_and_serialize_queries_inside_managed_session(monkeypatch):
    session = _ManagedSession()
    db_manager = Mock()
    db_manager.get_async_session.return_value = _AsyncSessionContext(session)
    monkeypatch.setattr("fast_domain.dependencies._db_manager", db_manager)
    monkeypatch.setattr(
        "fast_domain.dependencies.create_repository_instance", _repo_factory
    )

    result = await async_find_and_serialize(
        _AsyncRepository,
        filter_params={},
        pagination={"offset": 0, "limit": 10},
        order_params={"order_by": None},
        include_count=True,
    )

    assert result == {"total": 1, "items": [{"id": 1}]}
    assert session.active is False


def test_fetch_model_by_lookup_queries_inside_managed_session(monkeypatch):
    session = _ManagedSession()
    db_manager = Mock()
    db_manager.get_sync_session.return_value = _sync_session_context(session)
    monkeypatch.setattr("fast_domain.endpoints.base._db_manager", db_manager)
    monkeypatch.setattr(
        "fast_domain.endpoints.base.create_repository_instance", _repo_factory
    )

    def endpoint(task_id: int):
        pass

    repo, model = _fetch_model_by_lookup(
        _SyncRepository,
        "id",
        {"task_id": 1},
        inspect.signature(endpoint),
        session=None,
    )

    assert isinstance(repo, _SyncRepository)
    assert model.to_dict() == {"id": 1}
    assert session.active is False


@pytest.mark.asyncio
async def test_fetch_model_by_lookup_async_queries_inside_managed_session(monkeypatch):
    session = _ManagedSession()
    db_manager = Mock()
    db_manager.get_async_session.return_value = _AsyncSessionContext(session)
    monkeypatch.setattr("fast_domain.endpoints.base._db_manager", db_manager)
    monkeypatch.setattr(
        "fast_domain.endpoints.base.create_repository_instance", _repo_factory
    )

    async def endpoint(task_id: int):
        pass

    repo, model = await _fetch_model_by_lookup_async(
        _AsyncRepository,
        "id",
        {"task_id": 1},
        inspect.signature(endpoint),
        session=None,
    )

    assert isinstance(repo, _AsyncRepository)
    assert model.to_dict() == {"id": 1}
    assert session.active is False
