"""Unit Tests for Arq Redis startup hooks."""

import pytest
from unittest.mock import MagicMock, patch

from fast_domain.config import config
from fast_domain.arq.bootstrap import ensure_redis_running


class TestArqRedisStartup:
    """Arq Redis 自動起動フック のテスト"""

    def test_ensure_redis_running_disabled_when_arq_not_enabled(self):
        """config.arq.enable=False の時は何もしない"""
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
        """redis_docker_auto_start=False の時は何もしない"""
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
        """既に Redis が起動してる場合は start() を呼ばない"""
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
        """Redis が起動していない場合は compose 生成後に start() を呼ぶ"""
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

    def test_ensure_redis_running_passes_timeout_to_start(self):
        """タイムアウト値が設定可能（現在は未実装、将来的に対応予定）"""
        # TODO: redis_docker_start_timeout を start() に渡す機能は未実装
        # repom の DockerManager.start() は現在引数を取らない
        # 将来的に max_retries 対応が必要（別 Issue で対応）
        with patch("repom.redis.manage.RedisManager") as mock_manager_class:
            with patch("repom.redis.manage.generate") as mock_generate:
                mock_manager = MagicMock()
                mock_manager.is_running.return_value = False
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
                finally:
                    config.arq.enable = original_enable
                    config.arq.redis_docker_auto_start = original_auto_start
                    config.arq.redis_docker_start_timeout = original_timeout

    def test_ensure_redis_running_raises_on_timeout_error(self):
        """start() が TimeoutError を raise したら RuntimeError に変換する"""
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
