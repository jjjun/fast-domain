"""Unit tests for Redis bootstrap lifespan."""

import pytest
from fastapi import FastAPI
from unittest.mock import MagicMock, patch

from fast_domain.config import config


class TestRedisBootstrapLifespan:
    """Tests for redis_bootstrap_lifespan and bootstrap helpers."""

    @pytest.mark.asyncio
    async def test_bootstrap_lifespan_calls_ensure_redis_running(self):
        app = FastAPI()

        with patch("fast_domain.arq.bootstrap.ensure_redis_running") as mock_ensure:
            from fast_domain.arq.bootstrap import redis_bootstrap_lifespan

            async with redis_bootstrap_lifespan(app):
                mock_ensure.assert_called_once()

    def test_ensure_redis_running_disabled_when_arq_not_enabled(self):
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
        app = FastAPI()

        with patch(
            "fast_domain.arq.bootstrap.ensure_redis_running",
            side_effect=RuntimeError("bootstrap failed"),
        ):
            from fast_domain.arq.bootstrap import redis_bootstrap_lifespan

            with pytest.raises(RuntimeError, match="bootstrap failed"):
                async with redis_bootstrap_lifespan(app):
                    pass

    def test_start_redis_manager_uses_configured_wait_timeout(self):
        from fast_domain.arq.bootstrap import _start_redis_manager

        manager = type("DummyManager", (), {})()
        original_wait_for_service = MagicMock()
        manager.wait_for_service = original_wait_for_service
        manager.start = lambda: manager.wait_for_service()

        original_timeout = config.arq.redis_docker_start_timeout
        try:
            config.arq.redis_docker_start_timeout = 12
            _start_redis_manager(manager)
            original_wait_for_service.assert_called_once_with(max_retries=12)
        finally:
            config.arq.redis_docker_start_timeout = original_timeout
