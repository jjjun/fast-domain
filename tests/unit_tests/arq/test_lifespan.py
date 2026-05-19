"""
Unit Tests for Arq Lifespan

Mock を使用して lifespan の動作をテスト
"""

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI


class TestArqLifespan:
    """arq_lifespan のテスト"""

    @pytest.mark.asyncio
    async def test_arq_lifespan_initializes_and_closes_pool(self):
        """lifespan が Pool を初期化・クローズすることを確認"""
        # Mock
        mock_pool = AsyncMock()
        mock_pool.ping = AsyncMock(return_value=b"PONG")

        mock_get_redis_pool = AsyncMock(return_value=mock_pool)
        mock_close_redis_pool = AsyncMock()

        app = FastAPI()

        with patch("fast_domain.arq.dependencies.get_redis_pool", mock_get_redis_pool):
            with patch("fast_domain.arq.dependencies.close_redis_pool", mock_close_redis_pool):
                from fast_domain.arq.lifespan import arq_lifespan

                # Test: lifespan を実行
                async with arq_lifespan(app):
                    # Assert: 起動時処理
                    mock_get_redis_pool.assert_called_once()
                    mock_pool.ping.assert_called_once()

                # Assert: 終了時処理
                mock_close_redis_pool.assert_called_once()

    @pytest.mark.asyncio
    async def test_arq_lifespan_raises_on_initialization_error(self):
        """初期化エラー時に例外が発生することを確認"""
        # Mock: get_redis_pool がエラーを発生
        mock_get_redis_pool = AsyncMock(side_effect=Exception("Redis connection failed"))

        app = FastAPI()

        with patch("fast_domain.arq.dependencies.get_redis_pool", mock_get_redis_pool):
            from fast_domain.arq.lifespan import arq_lifespan

            # Test & Assert: 例外が発生
            with pytest.raises(Exception, match="Redis connection failed"):
                async with arq_lifespan(app):
                    pass

    @pytest.mark.asyncio
    async def test_arq_lifespan_raises_on_import_error(self):
        """arq がインストールされていない場合に ImportError が発生することを確認"""
        # Mock: get_redis_pool が ImportError を発生
        mock_get_redis_pool = AsyncMock(side_effect=ImportError("No module named 'arq'"))

        app = FastAPI()

        with patch("fast_domain.arq.dependencies.get_redis_pool", mock_get_redis_pool):
            from fast_domain.arq.lifespan import arq_lifespan

            # Test & Assert: ImportError が発生
            with pytest.raises(ImportError, match="No module named 'arq'"):
                async with arq_lifespan(app):
                    pass

    @pytest.mark.asyncio
    async def test_arq_lifespan_does_not_raise_on_close_error(self):
        """クローズ時のエラーは無視されることを確認"""
        # Mock
        mock_pool = AsyncMock()
        mock_pool.ping = AsyncMock(return_value=b"PONG")

        mock_get_redis_pool = AsyncMock(return_value=mock_pool)
        mock_close_redis_pool = AsyncMock(side_effect=Exception("Close failed"))

        app = FastAPI()

        with patch("fast_domain.arq.dependencies.get_redis_pool", mock_get_redis_pool):
            with patch("fast_domain.arq.dependencies.close_redis_pool", mock_close_redis_pool):
                from fast_domain.arq.lifespan import arq_lifespan

                # Test: lifespan を実行（エラーが発生しない）
                async with arq_lifespan(app):
                    pass

                # Assert: close_redis_pool は呼ばれた
                mock_close_redis_pool.assert_called_once()
