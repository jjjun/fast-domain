"""Unit tests for startup hooks.

Testing Guide:
- Mock-based fast unit tests
- Verify branching and error handling
"""
from __future__ import annotations

from unittest.mock import MagicMock
import pytest


@pytest.fixture
def arq_config_snapshot():
    """Snapshot and restore ArqConfig settings."""
    from fast_domain.config import config

    original = {
        "enable": config.arq.enable,
        "redis_docker_auto_start": config.arq.redis_docker_auto_start,
        "redis_docker_start_timeout": config.arq.redis_docker_start_timeout,
    }
    try:
        yield config
    finally:
        config.arq.enable = original["enable"]
        config.arq.redis_docker_auto_start = original["redis_docker_auto_start"]
        config.arq.redis_docker_start_timeout = original["redis_docker_start_timeout"]


def test_ensure_redis_running_skips_when_arq_disabled(arq_config_snapshot, monkeypatch):
    """Arq 無効時は Redis 起動処理を行わない。"""
    from fast_domain import startup_hooks

    arq_config_snapshot.arq.enable = False
    arq_config_snapshot.arq.redis_docker_auto_start = True

    mock_manage = MagicMock()
    monkeypatch.setattr(startup_hooks, "redis_manage", mock_manage)

    startup_hooks.ensure_redis_running()

    mock_manage.is_running.assert_not_called()
    mock_manage.start.assert_not_called()


def test_ensure_redis_running_skips_when_auto_start_disabled(arq_config_snapshot, monkeypatch):
    """自動起動が無効なら Redis 起動処理を行わない。"""
    from fast_domain import startup_hooks

    arq_config_snapshot.arq.enable = True
    arq_config_snapshot.arq.redis_docker_auto_start = False

    mock_manage = MagicMock()
    monkeypatch.setattr(startup_hooks, "redis_manage", mock_manage)

    startup_hooks.ensure_redis_running()

    mock_manage.is_running.assert_not_called()
    mock_manage.start.assert_not_called()


def test_ensure_redis_running_noop_when_running_and_ping_ok(arq_config_snapshot, monkeypatch):
    """Redis が稼働中で ping も OK の場合は起動しない。"""
    from fast_domain import startup_hooks

    arq_config_snapshot.arq.enable = True
    arq_config_snapshot.arq.redis_docker_auto_start = True

    mock_manage = MagicMock()
    mock_manage.is_running.return_value = True
    mock_manage._ping_redis.return_value = True
    monkeypatch.setattr(startup_hooks, "redis_manage", mock_manage)

    startup_hooks.ensure_redis_running()

    mock_manage.start.assert_not_called()


def test_ensure_redis_running_starts_when_not_running(arq_config_snapshot, monkeypatch):
    """Redis が稼働していない場合は起動する。"""
    from fast_domain import startup_hooks

    arq_config_snapshot.arq.enable = True
    arq_config_snapshot.arq.redis_docker_auto_start = True
    arq_config_snapshot.arq.redis_docker_start_timeout = 12

    mock_manage = MagicMock()
    mock_manage.is_running.return_value = False
    mock_manage._ping_redis.return_value = False
    monkeypatch.setattr(startup_hooks, "redis_manage", mock_manage)

    startup_hooks.ensure_redis_running()

    mock_manage.start.assert_called_once_with(max_retries=12)


def test_ensure_redis_running_raises_on_status_error(arq_config_snapshot, monkeypatch):
    """状態確認でエラーが出た場合は例外を返す。"""
    from fast_domain import startup_hooks

    arq_config_snapshot.arq.enable = True
    arq_config_snapshot.arq.redis_docker_auto_start = True

    mock_manage = MagicMock()
    mock_manage.is_running.side_effect = RuntimeError("docker missing")
    monkeypatch.setattr(startup_hooks, "redis_manage", mock_manage)

    with pytest.raises(RuntimeError, match="docker missing"):
        startup_hooks.ensure_redis_running()


def test_ensure_redis_running_raises_on_start_failure(arq_config_snapshot, monkeypatch):
    """Redis 起動失敗時は RuntimeError を返す。"""
    from fast_domain import startup_hooks

    arq_config_snapshot.arq.enable = True
    arq_config_snapshot.arq.redis_docker_auto_start = True

    mock_manage = MagicMock()
    mock_manage.is_running.return_value = False
    mock_manage._ping_redis.return_value = False
    mock_manage.start.side_effect = SystemExit(1)
    monkeypatch.setattr(startup_hooks, "redis_manage", mock_manage)

    with pytest.raises(RuntimeError, match="Failed to start Redis"):
        startup_hooks.ensure_redis_running()
