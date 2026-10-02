"""Unit tests for Redis bootstrap lifespan."""

from unittest.mock import patch

import pytest
from fastapi import FastAPI

from fast_domain.config import config


class TestRedisBootstrapLifespan:
    """Tests for redis_bootstrap_lifespan and ensure_redis_running."""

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
            with patch("repom.redis.manage.ensure_running") as ensure_running:
                from fast_domain.arq.bootstrap import ensure_redis_running

                ensure_redis_running()

                ensure_running.assert_not_called()
        finally:
            config.arq.enable = original_enable

    def test_ensure_redis_running_disabled_when_auto_start_false(self):
        original_enable = config.arq.enable
        original_auto_start = config.arq.redis_docker_auto_start
        try:
            config.arq.enable = True
            config.arq.redis_docker_auto_start = False
            with patch("repom.redis.manage.ensure_running") as ensure_running:
                from fast_domain.arq.bootstrap import ensure_redis_running

                ensure_redis_running()

                ensure_running.assert_not_called()
        finally:
            config.arq.enable = original_enable
            config.arq.redis_docker_auto_start = original_auto_start

    def test_ensure_redis_running_delegates_to_repom_with_configured_timeout(self):
        original_enable = config.arq.enable
        original_auto_start = config.arq.redis_docker_auto_start
        original_timeout = config.arq.redis_docker_start_timeout
        try:
            config.arq.enable = True
            config.arq.redis_docker_auto_start = True
            config.arq.redis_docker_start_timeout = 12
            with patch("repom.redis.manage.ensure_running") as ensure_running:
                from fast_domain.arq.bootstrap import ensure_redis_running

                ensure_redis_running()

                ensure_running.assert_called_once_with(timeout_seconds=12)
        finally:
            config.arq.enable = original_enable
            config.arq.redis_docker_auto_start = original_auto_start
            config.arq.redis_docker_start_timeout = original_timeout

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

    def test_ensure_redis_running_propagates_runtime_error(self):
        """repom.ensure_running が RuntimeError を投げたらそのまま伝搬する。"""
        with patch(
            "repom.redis.manage.ensure_running",
            side_effect=RuntimeError("Failed to start Redis via Docker"),
        ):
            original_enable = config.arq.enable
            original_auto_start = config.arq.redis_docker_auto_start
            try:
                config.arq.enable = True
                config.arq.redis_docker_auto_start = True

                from fast_domain.arq.bootstrap import ensure_redis_running

                with pytest.raises(RuntimeError, match="Failed to start Redis"):
                    ensure_redis_running()
            finally:
                config.arq.enable = original_enable
                config.arq.redis_docker_auto_start = original_auto_start
