"""Tests for BaseRepository Pattern A support.

Pattern A: __init__ なし、モデルを Generic から自動推論（推奨パターン）
Pattern B: 明示的な __init__（非推奨パターン）

Pattern A and Pattern B both work with repository helpers and CRUD decorators.
"""

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from repom import BaseRepository
from repom.database import Base, _db_manager
from sqlalchemy import Column, Integer, String

from fast_domain.dependencies import find_and_serialize
from fast_domain.repom import build_order_by_query_depends

# ========================================
# Test Model
# ========================================

class ItemModel(Base):
    __tablename__ = 'test_items_pattern_a'
    id = Column(Integer, primary_key=True)
    name = Column(String(100))


# ========================================
# Pattern A Repository (推奨パターン)
# ========================================

class ItemRepositoryPatternA(BaseRepository[ItemModel]):
    """Pattern A: __init__ を削除してモデルを自動推論"""
    pass  # __init__ なし


# ========================================
# Pattern B Repository (非推奨パターン)
# ========================================

class ItemRepositoryPatternB(BaseRepository[ItemModel]):
    """Pattern B: 明示的な __init__"""

    def __init__(self, session=None):
        super().__init__(ItemModel, session)


@pytest.fixture(autouse=True)
def setup_test_table(db_test):
    ItemModel.__table__.create(bind=db_test.bind, checkfirst=True)
    ItemModel.__table__.create(bind=_db_manager.get_sync_engine(), checkfirst=True)
    yield
    ItemModel.__table__.drop(bind=db_test.bind, checkfirst=True)
    ItemModel.__table__.drop(bind=_db_manager.get_sync_engine(), checkfirst=True)


# ========================================
# Tests: dependencies.py - find_and_serialize
# ========================================

class TestFindAndSerializePatternA:
    """find_and_serialize のテスト（Pattern A/B）"""

    @pytest.mark.parametrize(
        ("repository_class", "with_session"),
        [
            (ItemRepositoryPatternA, False),
            (ItemRepositoryPatternA, True),
            (ItemRepositoryPatternB, False),
        ],
        ids=(
            "pattern-a-without-session",
            "pattern-a-with-session",
            "pattern-b-without-session",
        ),
    )
    def test_find_and_serialize_supports_repository_patterns(
        self, db_test, repository_class, with_session
    ):
        result = find_and_serialize(
            repository_class,
            filter_params=None,
            pagination={'offset': 0, 'limit': 10},
            order_params={},
            session=db_test if with_session else None,
        )
        assert result is not None
        assert 'items' in result
        assert 'total' in result


# ========================================
# Tests: decorators.py - list_endpoint
# ========================================

class TestListEndpointPatternA:
    """list_endpoint のテスト（Pattern A/B）"""

    @pytest.mark.parametrize(
        "repository_class",
        [ItemRepositoryPatternA, ItemRepositoryPatternB],
        ids=("pattern-a", "pattern-b"),
    )
    def test_list_endpoint_supports_repository_patterns(self, repository_class):
        from fast_domain.dependencies import pagination_params
        from fast_domain.endpoints import list_endpoint

        app = FastAPI()

        @app.get("/items")
        @list_endpoint(repository_class)
        def read_items(
            pagination: dict = Depends(pagination_params),
            order_params: dict = Depends(build_order_by_query_depends(repository_class)),
        ):
            pass

        client = TestClient(app)
        response = client.get("/items")

        assert response.status_code == 200
        data = response.json()
        assert 'items' in data
        assert 'total' in data

# ========================================
# Tests: async_find_and_serialize
# ========================================

class TestAsyncFindAndSerializePatternA:
    """async_find_and_serialize のテスト（Pattern A/B）"""
