"""Unit tests for Redis bootstrap lifespan."""

import pytest
from fastapi import FastAPI
from unittest.mock import patch

from fast_domain.config import config


class TestRedisBootstrapLifespan:
    """redis_bootstrap_lifespan のテスト"""

    @pytest.mark.asyncio
    async def test_bootstrap_lifespan_calls_ensure_redis_running(self):
        """起動時に Redis bootstrap を実行する"""
        app = FastAPI()

        with patch("fast_domain.arq.bootstrap.ensure_redis_running") as mock_ensure:
            from fast_domain.arq.bootstrap import redis_bootstrap_lifespan

            async with redis_bootstrap_lifespan(app):
                mock_ensure.assert_called_once()

    def test_ensure_redis_running_disabled_when_arq_not_enabled(self):
        """Arq 無効時は Redis 管理処理を呼ばない"""
        original_enable = config.arq.enable
        try:
            config.arq.enable = False
            with patch("repom.redis.manage.RedisManager") as mock_manager:
                with patch("repom.redis.manage.generate") as mock_generate:
                    from fast_domain.arq.bootstrap import ensure_redis_running

                    ensure_redis_running()

                    mock_manager.assert_not_called()
                    mock_generate.assert_not_called()
        finally:
            config.arq.enable = original_enable

    @pytest.mark.asyncio
    async def test_bootstrap_lifespan_propagates_bootstrap_error(self):
        """bootstrap エラーはそのまま送出する"""
        app = FastAPI()

        with patch(
            "fast_domain.arq.bootstrap.ensure_redis_running",
            side_effect=RuntimeError("bootstrap failed"),
        ):
            from fast_domain.arq.bootstrap import redis_bootstrap_lifespan

            with pytest.raises(RuntimeError, match="bootstrap failed"):
                async with redis_bootstrap_lifespan(app):
                    pass
