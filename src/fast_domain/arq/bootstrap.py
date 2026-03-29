"""Bootstrap lifespan for optional Redis startup."""

from __future__ import annotations

from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI

from fast_domain.config import config

logger = logging.getLogger(__name__)


def _start_redis_manager(manager) -> None:
    """Start the Redis manager using the configured readiness timeout."""
    readiness_timeout = config.arq.redis_docker_start_timeout
    original_wait_for_service = manager.wait_for_service

    def wait_for_service_with_timeout(max_retries: int = readiness_timeout):
        return original_wait_for_service(max_retries=readiness_timeout)

    manager.wait_for_service = wait_for_service_with_timeout
    manager.start()


def ensure_redis_running() -> None:
    """Ensure Redis is running if auto-start is enabled."""
    if not config.arq.enable:
        return

    if not config.arq.redis_docker_auto_start:
        return

    from repom.redis.manage import RedisManager, generate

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
        generate()
        _start_redis_manager(manager)
    except (TimeoutError, SystemExit) as exc:
        raise RuntimeError(f"Failed to start Redis via Docker: {exc}") from exc


@asynccontextmanager
async def redis_bootstrap_lifespan(app: FastAPI):
    """Ensure Redis is available before the Arq pool is initialized."""
    logger.info("Ensuring Redis bootstrap for Arq")
    ensure_redis_running()
    yield
