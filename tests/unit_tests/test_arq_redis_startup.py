"""Unit tests for Arq Redis startup hooks."""

from unittest.mock import patch

import pytest

from fast_domain.arq.bootstrap import ensure_redis_running
from fast_domain.config import config


class TestArqRedisStartup:
    """Arq Redis startup hook tests."""

    def test_ensure_redis_running_disabled_when_arq_not_enabled(self):
        """No bootstrap work should run when Arq is disabled."""
        with patch("repom.redis.manage.ensure_running") as ensure_running:
            original_enable = config.arq.enable
            try:
                config.arq.enable = False
                ensure_redis_running()

                ensure_running.assert_not_called()
            finally:
                config.arq.enable = original_enable

    def test_ensure_redis_running_disabled_when_auto_start_false(self):
        """No bootstrap work should run when Redis auto-start is disabled."""
        with patch("repom.redis.manage.ensure_running") as ensure_running:
            original_enable = config.arq.enable
            original_auto_start = config.arq.redis_docker_auto_start
            try:
                config.arq.enable = True
                config.arq.redis_docker_auto_start = False
                ensure_redis_running()

                ensure_running.assert_not_called()
            finally:
                config.arq.enable = original_enable
                config.arq.redis_docker_auto_start = original_auto_start

    def test_ensure_redis_running_calls_repom_ensure_running(self):
        """ensure_redis_running は repom.redis.manage.ensure_running に委譲する。"""
        with patch("repom.redis.manage.ensure_running") as ensure_running:
            original_enable = config.arq.enable
            original_auto_start = config.arq.redis_docker_auto_start
            try:
                config.arq.enable = True
                config.arq.redis_docker_auto_start = True
                ensure_redis_running()

                ensure_running.assert_called_once()
            finally:
                config.arq.enable = original_enable
                config.arq.redis_docker_auto_start = original_auto_start

    def test_ensure_redis_running_passes_timeout_seconds(self):
        """Configured readiness timeout は timeout_seconds として伝搬する。"""
        with patch("repom.redis.manage.ensure_running") as ensure_running:
            original_enable = config.arq.enable
            original_auto_start = config.arq.redis_docker_auto_start
            original_timeout = config.arq.redis_docker_start_timeout
            try:
                config.arq.enable = True
                config.arq.redis_docker_auto_start = True
                config.arq.redis_docker_start_timeout = 45
                ensure_redis_running()

                ensure_running.assert_called_once_with(timeout_seconds=45)
            finally:
                config.arq.enable = original_enable
                config.arq.redis_docker_auto_start = original_auto_start
                config.arq.redis_docker_start_timeout = original_timeout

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

                with pytest.raises(RuntimeError, match="Failed to start Redis"):
                    ensure_redis_running()
            finally:
                config.arq.enable = original_enable
                config.arq.redis_docker_auto_start = original_auto_start
