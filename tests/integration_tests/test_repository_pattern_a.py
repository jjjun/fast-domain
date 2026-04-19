"""Tests for BaseRepository Pattern A support.

Pattern A: __init__ なし、モデルを Generic から自動推論（推奨パターン）
Pattern B: 明示的な __init__（非推奨パターン）

このテストは fast-domain-session-management-issue.md で報告された問題を検証します。
"""

import pytest
from fastapi import FastAPI, Depends
from fastapi.testclient import TestClient

from sqlalchemy import Column, Integer, String
from repom.database import Base, _db_manager
from repom import BaseRepository, build_order_by_query_depends

from fast_domain.dependencies import find_and_serialize, async_find_and_serialize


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


# ========================================
# Tests: dependencies.py - find_and_serialize
# ========================================

class TestFindAndSerializePatternA:
    """find_and_serialize のテスト（Pattern A/B）"""

    @pytest.fixture(autouse=True)
    def setup_test_table(self, db_test):
        """ItemModel のテーブルを作成"""
        ItemModel.__table__.create(bind=db_test.bind, checkfirst=True)
        ItemModel.__table__.create(bind=_db_manager.get_sync_engine(), checkfirst=True)
        yield
        ItemModel.__table__.drop(bind=db_test.bind, checkfirst=True)
        ItemModel.__table__.drop(bind=_db_manager.get_sync_engine(), checkfirst=True)

    def test_pattern_a_without_session_fails(self, db_test):
        """Pattern A: session=None でエラーが発生することを確認（修正前の動作）"""
        # 修正前は get_db_session() が呼ばれないため、session=None でエラーになる
        result = find_and_serialize(
            ItemRepositoryPatternA,
            filter_params=None,
            pagination={'page': 1, 'page_size': 10},
            order_params={},
            session=None
        )
        # 修正後は get_db_session() が自動的に使われるので成功する
        assert result is not None
        assert 'items' in result
        assert 'total' in result

    def test_pattern_a_with_session_works(self, db_test):
        """Pattern A: session を渡せば動作することを確認"""
        session = db_test
        result = find_and_serialize(
            ItemRepositoryPatternA,
            filter_params=None,
            pagination={'page': 1, 'page_size': 10},
            order_params={},
            session=session
        )
        assert result is not None
        assert 'items' in result
        assert 'total' in result

    def test_pattern_b_without_session_works(self, db_test):
        """Pattern B: session=None でも動作することを確認"""
        result = find_and_serialize(
            ItemRepositoryPatternB,
            filter_params=None,
            pagination={'page': 1, 'page_size': 10},
            order_params={},
            session=None
        )
        assert result is not None
        assert 'items' in result
        assert 'total' in result


# ========================================
# Tests: decorators.py - list_endpoint
# ========================================

class TestListEndpointPatternA:
    """list_endpoint のテスト（Pattern A/B）"""

    @pytest.fixture(autouse=True)
    def setup_test_table(self, db_test):
        """ItemModel のテーブルを作成"""
        ItemModel.__table__.create(bind=db_test.bind, checkfirst=True)
        ItemModel.__table__.create(bind=_db_manager.get_sync_engine(), checkfirst=True)
        yield
        ItemModel.__table__.drop(bind=db_test.bind, checkfirst=True)
        ItemModel.__table__.drop(bind=_db_manager.get_sync_engine(), checkfirst=True)

    def test_list_endpoint_pattern_a_without_session_fails(self, db_test):
        """Pattern A: session=None でエラーが発生することを確認"""
        from fast_domain.endpoints import list_endpoint
        from fast_domain.dependencies import pagination_params

        app = FastAPI()

        @app.get("/items")
        @list_endpoint(ItemRepositoryPatternA)
        def read_items(
            pagination: dict = Depends(pagination_params),
            order_params: dict = Depends(build_order_by_query_depends(ItemRepositoryPatternA)),
        ):
            pass

        client = TestClient(app)
        response = client.get("/items")

        # 修正後は成功するはず
        assert response.status_code == 200
        data = response.json()
        assert 'items' in data
        assert 'total' in data

    def test_list_endpoint_pattern_b_without_session_works(self, db_test):
        """Pattern B: session=None でも動作することを確認"""
        from fast_domain.endpoints import list_endpoint
        from fast_domain.dependencies import pagination_params

        app = FastAPI()

        @app.get("/items")
        @list_endpoint(ItemRepositoryPatternB)
        def read_items(
            pagination: dict = Depends(pagination_params),
            order_params: dict = Depends(build_order_by_query_depends(ItemRepositoryPatternB)),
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

    @pytest.mark.skip(reason="BaseRepository is sync-only. AsyncBaseRepository is required for async operations.")
    @pytest.mark.asyncio
    async def test_async_pattern_a_without_session_fails(self, db_test):
        """Pattern A: async で session=None でエラーが発生することを確認"""
        result = await async_find_and_serialize(
            ItemRepositoryPatternA,
            filter_params={},
            pagination={'page': 1, 'page_size': 10},
            order_params={},
            session=None
        )
        # 修正後は get_async_db_session() が自動的に使われるので成功する
        assert result is not None
        assert 'items' in result
        assert 'total' in result
