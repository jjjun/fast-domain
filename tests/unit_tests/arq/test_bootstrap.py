"""Unit tests for Redis bootstrap lifespan."""

from unittest.mock import patch

import pytest
from fastapi import FastAPI

from fast_domain.config import config


class TestRedisBootstrapLifespan:
    """Tests for redis_bootstrap_lifespan and ensure_redis_running."""

    async def test_bootstrap_lifespan_calls_ensure_redis_running(self):
        app = FastAPI()

        with patch("fast_domain.arq.bootstrap.ensure_redis_running") as mock_ensure:
            from fast_domain.arq.bootstrap import redis_bootstrap_lifespan

            async with redis_bootstrap_lifespan(app):
                mock_ensure.assert_called_once()

    def test_ensure_redis_running_disabled_when_arq_not_enabled(self, monkeypatch):
        monkeypatch.setattr(config.arq, "enable", False)
        with patch("repom.redis.manage.ensure_running") as ensure_running:
            from fast_domain.arq.bootstrap import ensure_redis_running

            ensure_redis_running()

            ensure_running.assert_not_called()

    def test_ensure_redis_running_disabled_when_auto_start_false(self, monkeypatch):
        monkeypatch.setattr(config.arq, "enable", True)
        monkeypatch.setattr(config.arq, "redis_docker_auto_start", False)
        with patch("repom.redis.manage.ensure_running") as ensure_running:
            from fast_domain.arq.bootstrap import ensure_redis_running

            ensure_redis_running()

            ensure_running.assert_not_called()

    def test_ensure_redis_running_delegates_to_repom_with_configured_timeout(
        self, monkeypatch
    ):
        monkeypatch.setattr(config.arq, "enable", True)
        monkeypatch.setattr(config.arq, "redis_docker_auto_start", True)
        monkeypatch.setattr(config.arq, "redis_docker_start_timeout", 12)
        with patch("repom.redis.manage.ensure_running") as ensure_running:
            from fast_domain.arq.bootstrap import ensure_redis_running

            ensure_redis_running()

            ensure_running.assert_called_once_with(timeout_seconds=12)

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

    def test_ensure_redis_running_propagates_runtime_error(self, monkeypatch):
        """repom.ensure_running が RuntimeError を投げたらそのまま伝搬する。"""
        monkeypatch.setattr(config.arq, "enable", True)
        monkeypatch.setattr(config.arq, "redis_docker_auto_start", True)
        with patch(
            "repom.redis.manage.ensure_running",
            side_effect=RuntimeError("Failed to start Redis via Docker"),
        ):
            from fast_domain.arq.bootstrap import ensure_redis_running

            with pytest.raises(RuntimeError, match="Failed to start Redis"):
                ensure_redis_running()
