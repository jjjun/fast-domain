"""Bootstrap lifespan for optional PostgreSQL Docker startup."""

from __future__ import annotations

from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI

from fast_domain.config import config as fast_domain_config
from repom.config import config as repom_config

logger = logging.getLogger(__name__)


def _start_postgres_manager(manager) -> None:
    """Start PostgreSQL using the configured readiness timeout."""
    readiness_timeout = fast_domain_config.db.postgres_docker_start_timeout
    original_wait_for_service = manager.wait_for_service

    def wait_for_service_with_timeout():
        return original_wait_for_service(max_retries=readiness_timeout)

    manager.wait_for_service = wait_for_service_with_timeout
    manager.start()


def _is_pgadmin_enabled() -> bool:
    return bool(getattr(repom_config.pgadmin.container, "enabled", False))


def _is_pgadmin_running() -> bool:
    """Return whether the configured pgAdmin container is running."""
    if not _is_pgadmin_enabled():
        return True

    from repom._.docker_manager import DockerCommandExecutor

    container_name = repom_config.pgadmin.container.get_container_name()
    return DockerCommandExecutor.is_container_running(container_name)


def ensure_postgres_running() -> None:
    """Ensure PostgreSQL and pgAdmin are running when auto-start is enabled."""
    if not fast_domain_config.db.postgres_docker_auto_start:
        return

    if repom_config.db_type != "postgres":
        return

    from repom.postgres.manage import PostgresManager, generate

    manager = PostgresManager()

    try:
        postgres_running = manager.is_running()
        pgadmin_running = _is_pgadmin_running()
    except FileNotFoundError as exc:
        raise RuntimeError(f"PostgreSQL Docker status check failed: {exc}") from exc
    except RuntimeError as exc:
        logger.error("PostgreSQL Docker status check failed: %s", exc)
        raise

    if postgres_running and pgadmin_running:
        logger.info("PostgreSQL and pgAdmin containers already running")
        return

    logger.info(
        "PostgreSQL auto-start enabled; starting Docker services "
        "(postgres=%s, pgadmin=%s)",
        postgres_running,
        pgadmin_running,
    )
    try:
        generate()
        _start_postgres_manager(manager)
    except (TimeoutError, SystemExit) as exc:
        raise RuntimeError(f"Failed to start PostgreSQL via Docker: {exc}") from exc


@asynccontextmanager
async def postgres_bootstrap_lifespan(app: FastAPI):
    """Ensure PostgreSQL is available before DB-backed startup work runs."""
    logger.info("Ensuring PostgreSQL bootstrap")
    ensure_postgres_running()
    yield
