"""Unit tests for Arq Redis startup hooks."""

import pytest
from unittest.mock import MagicMock, patch

from fast_domain.arq.bootstrap import ensure_redis_running
from fast_domain.config import config


class TestArqRedisStartup:
    """Arq Redis startup hook tests."""

    def test_ensure_redis_running_disabled_when_arq_not_enabled(self):
        """No bootstrap work should run when Arq is disabled."""
        with patch("repom.redis.manage.RedisManager") as mock_manager:
            with patch("repom.redis.manage.generate") as mock_generate:
                original_enable = config.arq.enable
                try:
                    config.arq.enable = False
                    ensure_redis_running()

                    mock_manager.assert_not_called()
                    mock_generate.assert_not_called()
                finally:
                    config.arq.enable = original_enable

    def test_ensure_redis_running_disabled_when_auto_start_false(self):
        """No bootstrap work should run when Redis auto-start is disabled."""
        with patch("repom.redis.manage.RedisManager") as mock_manager:
            with patch("repom.redis.manage.generate") as mock_generate:
                original_enable = config.arq.enable
                original_auto_start = config.arq.redis_docker_auto_start
                try:
                    config.arq.enable = True
                    config.arq.redis_docker_auto_start = False
                    ensure_redis_running()

                    mock_manager.assert_not_called()
                    mock_generate.assert_not_called()
                finally:
                    config.arq.enable = original_enable
                    config.arq.redis_docker_auto_start = original_auto_start

    def test_ensure_redis_running_skips_start_when_already_running(self):
        """Start should be skipped when the Redis container is already running."""
        with patch("repom.redis.manage.RedisManager") as mock_manager_class:
            with patch("repom.redis.manage.generate") as mock_generate:
                mock_manager = MagicMock()
                mock_manager.is_running.return_value = True
                mock_manager_class.return_value = mock_manager

                original_enable = config.arq.enable
                original_auto_start = config.arq.redis_docker_auto_start
                try:
                    config.arq.enable = True
                    config.arq.redis_docker_auto_start = True
                    ensure_redis_running()

                    mock_manager.start.assert_not_called()
                    mock_generate.assert_not_called()
                finally:
                    config.arq.enable = original_enable
                    config.arq.redis_docker_auto_start = original_auto_start

    def test_ensure_redis_running_calls_start_when_not_running(self):
        """Compose generation and manager start should run when Redis is absent."""
        with patch("repom.redis.manage.RedisManager") as mock_manager_class:
            with patch("repom.redis.manage.generate") as mock_generate:
                mock_manager = MagicMock()
                mock_manager.is_running.return_value = False
                mock_manager_class.return_value = mock_manager

                original_enable = config.arq.enable
                original_auto_start = config.arq.redis_docker_auto_start
                try:
                    config.arq.enable = True
                    config.arq.redis_docker_auto_start = True
                    ensure_redis_running()

                    mock_generate.assert_called_once()
                    mock_manager.start.assert_called_once()
                finally:
                    config.arq.enable = original_enable
                    config.arq.redis_docker_auto_start = original_auto_start

    def test_ensure_redis_running_passes_timeout_to_wait_for_service(self):
        """Configured readiness timeout should reach wait_for_service()."""
        with patch("repom.redis.manage.RedisManager") as mock_manager_class:
            with patch("repom.redis.manage.generate") as mock_generate:
                mock_manager = MagicMock()
                mock_manager.is_running.return_value = False
                original_wait_for_service = MagicMock()
                mock_manager.wait_for_service = original_wait_for_service
                mock_manager.start.side_effect = lambda: mock_manager.wait_for_service()
                mock_manager_class.return_value = mock_manager

                original_enable = config.arq.enable
                original_auto_start = config.arq.redis_docker_auto_start
                original_timeout = config.arq.redis_docker_start_timeout
                try:
                    config.arq.enable = True
                    config.arq.redis_docker_auto_start = True
                    config.arq.redis_docker_start_timeout = 45
                    ensure_redis_running()

                    mock_generate.assert_called_once()
                    mock_manager.start.assert_called_once()
                    original_wait_for_service.assert_called_once_with(max_retries=45)
                finally:
                    config.arq.enable = original_enable
                    config.arq.redis_docker_auto_start = original_auto_start
                    config.arq.redis_docker_start_timeout = original_timeout

    def test_ensure_redis_running_raises_on_timeout_error(self):
        """TimeoutError from manager.start() should become RuntimeError."""
        with patch("repom.redis.manage.RedisManager") as mock_manager_class:
            with patch("repom.redis.manage.generate") as mock_generate:
                mock_manager = MagicMock()
                mock_manager.is_running.return_value = False
                mock_manager.start.side_effect = TimeoutError(
                    "Redis did not start within 30 seconds"
                )
                mock_manager_class.return_value = mock_manager

                original_enable = config.arq.enable
                original_auto_start = config.arq.redis_docker_auto_start
                try:
                    config.arq.enable = True
                    config.arq.redis_docker_auto_start = True

                    with pytest.raises(RuntimeError):
                        ensure_redis_running()

                    mock_generate.assert_called_once()
                finally:
                    config.arq.enable = original_enable
                    config.arq.redis_docker_auto_start = original_auto_start
