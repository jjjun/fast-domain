"""
Unit Tests for Arq Dependencies

Mock を使用して Redis 接続をシミュレート
"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from repom.redis import RedisConfig


class TestGetRedisPool:
    """get_redis_pool のテスト"""

    async def test_get_redis_pool_creates_new_pool(self):
        """Redis Pool が repom_config.redis.* から接続値を取って作成されることを確認"""
        # Setup: dependencies モジュールの _redis_pool をリセット
        import fast_domain.arq.dependencies as deps
        deps._redis_pool = None

        # Mock: config と arq パッケージ
        mock_pool = AsyncMock()
        mock_create_pool = AsyncMock(return_value=mock_pool)

        with patch("fast_domain.config.config") as mock_fd_config:
            mock_fd_config.arq.enable = True

            with patch("repom.config.config") as mock_repom_config:
                mock_repom_config.redis = RedisConfig(
                    host="localhost",
                    port=6379,  # Mock: 標準ポート
                    database=0,
                    password="",
                )
                mock_repom_config.redis_connection_kwargs.return_value = (
                    mock_repom_config.redis.connection_kwargs()
                )

                with patch("arq.create_pool", mock_create_pool):
                    with patch("arq.connections.RedisSettings") as mock_redis_settings:
                        # Test
                        pool = await deps.get_redis_pool()

                        # Assert
                        assert pool == mock_pool
                        mock_redis_settings.assert_called_once_with(
                            host="localhost",
                            port=6379,
                            database=0,
                            password=None,
                        )
                        mock_create_pool.assert_called_once()

        # Cleanup
        deps._redis_pool = None

    async def test_get_redis_pool_passes_configured_password(self):
        """Redis Pool should authenticate when repom Redis config has a password."""
        import fast_domain.arq.dependencies as deps

        deps._redis_pool = None
        mock_pool = AsyncMock()
        mock_create_pool = AsyncMock(return_value=mock_pool)

        with patch("fast_domain.config.config") as mock_fd_config:
            mock_fd_config.arq.enable = True

            with patch("repom.config.config") as mock_repom_config:
                mock_repom_config.redis = RedisConfig(
                    host="localhost",
                    port=6379,
                    database=0,
                    password="redis-secret",
                )
                mock_repom_config.redis_connection_kwargs.return_value = (
                    mock_repom_config.redis.connection_kwargs()
                )

                with patch("arq.create_pool", mock_create_pool):
                    with patch("arq.connections.RedisSettings") as mock_redis_settings:
                        pool = await deps.get_redis_pool()

                        assert pool == mock_pool
                        mock_redis_settings.assert_called_once_with(
                            host="localhost",
                            port=6379,
                            database=0,
                            password="redis-secret",
                        )
                        mock_create_pool.assert_called_once()

        deps._redis_pool = None

    async def test_get_redis_pool_returns_existing_pool(self):
        """既存の Redis Pool を返すことを確認"""
        # Setup: 既存の Pool を設定
        import fast_domain.arq.dependencies as deps
        mock_existing_pool = AsyncMock()
        deps._redis_pool = mock_existing_pool

        # Test
        pool = await deps.get_redis_pool()

        # Assert: 既存の Pool が返される
        assert pool == mock_existing_pool

        # Cleanup
        deps._redis_pool = None

    async def test_get_redis_pool_concurrent_first_call_creates_one_pool(self):
        """Concurrent first calls should share one Redis pool."""
        import fast_domain.arq.dependencies as deps

        deps._redis_pool = None
        created_pools = []

        async def create_pool(_redis_settings):
            await asyncio.sleep(0)
            pool = MagicMock()
            created_pools.append(pool)
            return pool

        mock_create_pool = AsyncMock(side_effect=create_pool)

        with patch("fast_domain.config.config") as mock_fd_config:
            mock_fd_config.arq.enable = True

            with patch("repom.config.config") as mock_repom_config:
                mock_repom_config.redis = RedisConfig(
                    host="localhost",
                    port=6379,
                    database=0,
                    password=None,
                )
                mock_repom_config.redis_connection_kwargs.return_value = (
                    mock_repom_config.redis.connection_kwargs()
                )

                with patch("arq.create_pool", mock_create_pool):
                    with patch("arq.connections.RedisSettings"):
                        pools = await asyncio.gather(
                            *(deps.get_redis_pool() for _ in range(10))
                        )

        assert len(created_pools) == 1
        assert mock_create_pool.call_count == 1
        assert pools == [created_pools[0]] * 10

        deps._redis_pool = None

    async def test_get_redis_pool_propagates_redis_policy_error(self):
        import fast_domain.arq.dependencies as deps

        deps._redis_pool = None
        mock_create_pool = AsyncMock()

        with patch("fast_domain.config.config") as mock_fd_config:
            mock_fd_config.arq.enable = True

            with patch("repom.config.config") as mock_repom_config:
                mock_repom_config.redis_connection_kwargs.side_effect = ValueError(
                    "REDIS_ALLOW_INSECURE_REMOTE=true is required"
                )

                with patch("arq.create_pool", mock_create_pool):
                    with pytest.raises(
                        ValueError,
                        match="REDIS_ALLOW_INSECURE_REMOTE=true",
                    ):
                        await deps.get_redis_pool()

        mock_create_pool.assert_not_awaited()
        deps._redis_pool = None

    async def test_get_redis_pool_raises_import_error_when_arq_not_installed(self):
        """arq がインストールされていない場合に ImportError が発生することを確認"""
        # Setup
        import fast_domain.arq.dependencies as deps
        deps._redis_pool = None

        # Mock: arq パッケージが存在しない
        with patch.dict("sys.modules", {"arq": None}):
            with patch("fast_domain.config.config") as mock_config:
                mock_config.arq.enable = True

                # Test & Assert
                with pytest.raises(ImportError, match="arq package is required"):
                    await deps.get_redis_pool()

        # Cleanup
        deps._redis_pool = None

    async def test_get_redis_pool_raises_runtime_error_when_not_enabled(self):
        """config.arq.enable が False の場合に RuntimeError が発生することを確認"""
        # Setup
        import fast_domain.arq.dependencies as deps
        deps._redis_pool = None

        # Mock: Arq が無効
        with patch("fast_domain.config.config") as mock_config:
            mock_config.arq.enable = False

            with patch("arq.create_pool", AsyncMock()):
                # Test & Assert
                with pytest.raises(RuntimeError, match="Arq is not enabled"):
                    await deps.get_redis_pool()

        # Cleanup
        deps._redis_pool = None


class TestCloseRedisPool:
    """close_redis_pool のテスト"""

    async def test_close_redis_pool_closes_existing_pool(self):
        """既存の Redis Pool をクローズすることを確認"""
        # Setup: 既存の Pool を設定
        import fast_domain.arq.dependencies as deps
        mock_pool = AsyncMock()
        deps._redis_pool = mock_pool

        # Test
        await deps.close_redis_pool()

        # Assert
        mock_pool.close.assert_called_once()
        assert deps._redis_pool is None

    async def test_close_redis_pool_does_nothing_when_no_pool(self):
        """Pool が存在しない場合に何もしないことを確認"""
        # Setup
        import fast_domain.arq.dependencies as deps
        deps._redis_pool = None

        # Test: エラーが発生しない
        await deps.close_redis_pool()

        # Assert: _redis_pool は None のまま
        assert deps._redis_pool is None
