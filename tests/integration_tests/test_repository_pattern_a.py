"""Tests for BaseRepository Pattern A support.

Pattern A: __init__ なし、モデルを Generic から自動推論（推奨パターン）
Pattern B: 明示的な __init__（非推奨パターン）

このテストは fast-domain-session-management-issue.md で報告された問題を検証します。
"""

import pytest
from fastapi import FastAPI, Depends
from fastapi.testclient import TestClient

from sqlalchemy import Column, Integer, String
from repom.database import Base
from repom.base_repository import BaseRepository

from fast_domain.dependencies import find_and_serialize, async_find_and_serialize


# ========================================
# Test Model
# ========================================

class TestItemModel(Base):
    __tablename__ = 'test_items_pattern_a'
    id = Column(Integer, primary_key=True)
    name = Column(String(100))


# ========================================
# Pattern A Repository (推奨パターン)
# ========================================

class TestItemRepositoryPatternA(BaseRepository[TestItemModel]):
    """Pattern A: __init__ を削除してモデルを自動推論"""
    pass  # __init__ なし


# ========================================
# Pattern B Repository (非推奨パターン)
# ========================================

class TestItemRepositoryPatternB(BaseRepository[TestItemModel]):
    """Pattern B: 明示的な __init__"""

    def __init__(self, session=None):
        super().__init__(TestItemModel, session)


# ========================================
# Tests: dependencies.py - find_and_serialize
# ========================================

class TestFindAndSerializePatternA:
    """find_and_serialize のテスト（Pattern A/B）"""

    @pytest.fixture(autouse=True)
    def setup_test_table(self, db_test):
        """TestItemModel のテーブルを作成"""
        TestItemModel.__table__.create(bind=db_test.bind, checkfirst=True)
        yield
        TestItemModel.__table__.drop(bind=db_test.bind, checkfirst=True)

    def test_pattern_a_without_session_fails(self, db_test):
        """Pattern A: session=None でエラーが発生することを確認（修正前の動作）"""
        # 修正前は get_db_session() が呼ばれないため、session=None でエラーになる
        result = find_and_serialize(
            TestItemRepositoryPatternA,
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
            TestItemRepositoryPatternA,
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
            TestItemRepositoryPatternB,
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
        """TestItemModel のテーブルを作成"""
        TestItemModel.__table__.create(bind=db_test.bind, checkfirst=True)
        yield
        TestItemModel.__table__.drop(bind=db_test.bind, checkfirst=True)

    def test_list_endpoint_pattern_a_without_session_fails(self, db_test):
        """Pattern A: session=None でエラーが発生することを確認"""
        from fast_domain.decorators import list_endpoint
        from fast_domain.dependencies import pagination_params, order_by_params

        app = FastAPI()

        @app.get("/items")
        @list_endpoint(TestItemRepositoryPatternA)
        def read_items(
            pagination: dict = Depends(pagination_params),
            order_params: dict = Depends(order_by_params),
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
        from fast_domain.decorators import list_endpoint
        from fast_domain.dependencies import pagination_params, order_by_params

        app = FastAPI()

        @app.get("/items")
        @list_endpoint(TestItemRepositoryPatternB)
        def read_items(
            pagination: dict = Depends(pagination_params),
            order_params: dict = Depends(order_by_params),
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
            TestItemRepositoryPatternA,
            filter_params={},
            pagination={'page': 1, 'page_size': 10},
            order_params={},
            session=None
        )
        # 修正後は get_async_db_session() が自動的に使われるので成功する
        assert result is not None
        assert 'items' in result
        assert 'total' in result
