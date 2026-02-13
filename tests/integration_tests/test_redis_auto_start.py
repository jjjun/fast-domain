"""Integration tests for Redis auto-start hook.

These tests run only when USE_REAL_REDIS=true.
"""
from __future__ import annotations

import os
import pytest

from fast_domain.arq.scripts.redis import manage as redis_manage
from fast_domain.startup_hooks import ensure_redis_running


USE_REAL_REDIS = os.getenv("USE_REAL_REDIS", "false").lower() == "true"


pytestmark = pytest.mark.skipif(
    not USE_REAL_REDIS,
    reason="USE_REAL_REDIS=true is required for Redis auto-start tests",
)


@pytest.fixture
def arq_auto_start_config():
    """Enable Redis auto-start and restore config after test."""
    from fast_domain.config import config

    snapshot = {
        "enable": config.arq.enable,
        "redis_docker_auto_start": config.arq.redis_docker_auto_start,
        "redis_docker_start_timeout": config.arq.redis_docker_start_timeout,
    }

    config.arq.enable = True
    config.arq.redis_docker_auto_start = True
    config.arq.redis_docker_start_timeout = 30

    try:
        yield
    finally:
        config.arq.enable = snapshot["enable"]
        config.arq.redis_docker_auto_start = snapshot["redis_docker_auto_start"]
        config.arq.redis_docker_start_timeout = snapshot["redis_docker_start_timeout"]


def test_ensure_redis_running_auto_starts(arq_auto_start_config):
    """ensure_redis_running should result in a running Redis container."""
    ensure_redis_running()

    assert redis_manage.is_running() is True
    assert redis_manage._ping_redis() is True
