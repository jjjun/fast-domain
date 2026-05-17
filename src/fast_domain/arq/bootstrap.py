"""Bootstrap lifespan for optional Redis startup."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from fast_domain.config import config

logger = logging.getLogger(__name__)


def ensure_redis_running() -> None:
    """Ensure Redis is running if auto-start is enabled."""
    if not config.arq.enable:
        return

    if not config.arq.redis_docker_auto_start:
        return

    from repom.redis.manage import ensure_running

    logger.info("Redis auto-start enabled; ensuring container via repom")
    ensure_running(timeout_seconds=config.arq.redis_docker_start_timeout)


@asynccontextmanager
async def redis_bootstrap_lifespan(app: FastAPI):
    """Ensure Redis is available before the Arq pool is initialized."""
    logger.info("Ensuring Redis bootstrap for Arq")
    ensure_redis_running()
    yield
