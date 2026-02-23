"""Startup hooks for optional service bootstrap."""

from __future__ import annotations

import logging

from fast_domain.config import config

logger = logging.getLogger(__name__)


def ensure_redis_running() -> None:
    """Ensure Redis is running if auto-start is enabled.

    Uses repom's RedisManager for unified Docker management.
    """
    if not config.arq.enable:
        return

    if not config.arq.redis_docker_auto_start:
        return

    from repom.redis.manage import RedisManager

    manager = RedisManager()

    try:
        if manager.is_running():
            logger.info("Redis container already running")
            return
    except RuntimeError as exc:
        logger.error("Redis status check failed: %s", exc)
        raise

    logger.info("Redis auto-start enabled; starting container")
    try:
        manager.start(max_retries=config.arq.redis_docker_start_timeout)
    except TimeoutError as exc:
        raise RuntimeError(f"Failed to start Redis via Docker: {exc}") from exc
