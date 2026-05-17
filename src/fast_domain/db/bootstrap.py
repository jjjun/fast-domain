"""Bootstrap lifespan for optional PostgreSQL Docker startup."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from fast_domain.config import config as fast_domain_config
from repom.config import config as repom_config

logger = logging.getLogger(__name__)


def ensure_postgres_running() -> None:
    """Ensure PostgreSQL (and pgAdmin if enabled) are running when auto-start is on."""
    if not fast_domain_config.db.postgres_docker_auto_start:
        return

    if repom_config.db_type != "postgres":
        return

    from repom.postgres.manage import ensure_running

    logger.info("PostgreSQL auto-start enabled; ensuring containers via repom")
    ensure_running(
        timeout_seconds=fast_domain_config.db.postgres_docker_start_timeout,
    )


@asynccontextmanager
async def postgres_bootstrap_lifespan(app: FastAPI):
    """Ensure PostgreSQL is available before DB-backed startup work runs."""
    logger.info("Ensuring PostgreSQL bootstrap")
    ensure_postgres_running()
    yield
