"""Startup hooks for optional service bootstrap."""

from __future__ import annotations

import logging

from fast_domain.config import config
from fast_domain.arq.scripts.redis import manage as redis_manage

logger = logging.getLogger(__name__)


def ensure_redis_running() -> None:
    """Ensure Redis is running if auto-start is enabled."""
    if not config.arq.enable:
        return

    if not config.arq.redis_docker_auto_start:
        return

    try:
        if redis_manage.is_running() and _redis_ping_ok():
            logger.info("Redis container already running")
            return
    except RuntimeError as exc:
        logger.error("Redis auto-start check failed: %s", exc)
        raise

    logger.info("Redis auto-start enabled; starting container")
    try:
        redis_manage.start(max_retries=config.arq.redis_docker_start_timeout)
    except SystemExit as exc:
        raise RuntimeError("Failed to start Redis via Docker") from exc


def _redis_ping_ok() -> bool:
    """Return True if Redis responds to ping in the container."""
    try:
        return redis_manage._ping_redis()
    except Exception:
        return False
