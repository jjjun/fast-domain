"""Unit tests for PostgreSQL Docker bootstrap."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI


def _fake_fast_domain_config(*, auto_start: bool = True, timeout: int = 30):
    return SimpleNamespace(
        db=SimpleNamespace(
            postgres_docker_auto_start=auto_start,
            postgres_docker_start_timeout=timeout,
        )
    )


def _fake_repom_config(*, db_type: str = "postgres", pgadmin_enabled: bool = True):
    pgadmin_container = SimpleNamespace(
        enabled=pgadmin_enabled,
        get_container_name=lambda: "fast_domain_pgadmin",
    )
    return SimpleNamespace(
        db_type=db_type,
        pgadmin=SimpleNamespace(container=pgadmin_container),
    )


def _patch_configs(
    monkeypatch,
    *,
    auto_start=True,
    db_type="postgres",
    pgadmin_enabled=True,
    timeout=30,
):
    from fast_domain.db import bootstrap

    monkeypatch.setattr(
        bootstrap,
        "fast_domain_config",
        _fake_fast_domain_config(auto_start=auto_start, timeout=timeout),
    )
    monkeypatch.setattr(
        bootstrap,
        "repom_config",
        _fake_repom_config(db_type=db_type, pgadmin_enabled=pgadmin_enabled),
    )
    return bootstrap


def _manager(*, postgres_running: bool, start_side_effect=None):
    manager = MagicMock()
    manager.is_running.return_value = postgres_running
    manager.wait_for_service = MagicMock()
    if start_side_effect is not None:
        manager.start.side_effect = start_side_effect
    return manager


def test_ensure_postgres_running_disabled_when_auto_start_false(monkeypatch):
    bootstrap = _patch_configs(monkeypatch, auto_start=False)

    with patch("repom.postgres.manage.PostgresManager") as manager_class:
        with patch("repom.postgres.manage.generate") as generate:
            bootstrap.ensure_postgres_running()

    manager_class.assert_not_called()
    generate.assert_not_called()


def test_ensure_postgres_running_skips_non_postgres_db(monkeypatch):
    bootstrap = _patch_configs(monkeypatch, db_type="sqlite")

    with patch("repom.postgres.manage.PostgresManager") as manager_class:
        with patch("repom.postgres.manage.generate") as generate:
            bootstrap.ensure_postgres_running()

    manager_class.assert_not_called()
    generate.assert_not_called()


def test_ensure_postgres_running_skips_when_postgres_and_pgadmin_running(monkeypatch):
    bootstrap = _patch_configs(monkeypatch)
    manager = _manager(postgres_running=True)

    with patch("repom.postgres.manage.PostgresManager", return_value=manager):
        with patch("repom.postgres.manage.generate") as generate:
            with patch(
                "repom._.docker_manager.DockerCommandExecutor.is_container_running",
                return_value=True,
            ) as pgadmin_status:
                bootstrap.ensure_postgres_running()

    pgadmin_status.assert_called_once_with("fast_domain_pgadmin")
    generate.assert_not_called()
    manager.start.assert_not_called()


def test_ensure_postgres_running_starts_when_postgres_stopped(monkeypatch):
    bootstrap = _patch_configs(monkeypatch)
    manager = _manager(postgres_running=False)

    with patch("repom.postgres.manage.PostgresManager", return_value=manager):
        with patch("repom.postgres.manage.generate") as generate:
            with patch(
                "repom._.docker_manager.DockerCommandExecutor.is_container_running",
                return_value=True,
            ):
                bootstrap.ensure_postgres_running()

    generate.assert_called_once()
    manager.start.assert_called_once()


def test_ensure_postgres_running_starts_when_only_pgadmin_stopped(monkeypatch):
    bootstrap = _patch_configs(monkeypatch)
    manager = _manager(postgres_running=True)

    with patch("repom.postgres.manage.PostgresManager", return_value=manager):
        with patch("repom.postgres.manage.generate") as generate:
            with patch(
                "repom._.docker_manager.DockerCommandExecutor.is_container_running",
                return_value=False,
            ):
                bootstrap.ensure_postgres_running()

    generate.assert_called_once()
    manager.start.assert_called_once()


def test_ensure_postgres_running_does_not_check_pgadmin_when_disabled(monkeypatch):
    bootstrap = _patch_configs(monkeypatch, pgadmin_enabled=False)
    manager = _manager(postgres_running=True)

    with patch("repom.postgres.manage.PostgresManager", return_value=manager):
        with patch("repom.postgres.manage.generate") as generate:
            with patch(
                "repom._.docker_manager.DockerCommandExecutor.is_container_running",
            ) as pgadmin_status:
                bootstrap.ensure_postgres_running()

    pgadmin_status.assert_not_called()
    generate.assert_not_called()
    manager.start.assert_not_called()


def test_start_postgres_manager_uses_configured_wait_timeout(monkeypatch):
    bootstrap = _patch_configs(monkeypatch, timeout=45)
    manager = _manager(
        postgres_running=False,
        start_side_effect=lambda: manager.wait_for_service(),
    )
    original_wait_for_service = manager.wait_for_service

    bootstrap._start_postgres_manager(manager)

    original_wait_for_service.assert_called_once_with(max_retries=45)


def test_ensure_postgres_running_raises_runtime_error_on_start_failure(monkeypatch):
    bootstrap = _patch_configs(monkeypatch)
    manager = _manager(postgres_running=False, start_side_effect=SystemExit(1))

    with patch("repom.postgres.manage.PostgresManager", return_value=manager):
        with patch("repom.postgres.manage.generate"):
            with patch(
                "repom._.docker_manager.DockerCommandExecutor.is_container_running",
                return_value=True,
            ):
                with pytest.raises(RuntimeError, match="Failed to start PostgreSQL"):
                    bootstrap.ensure_postgres_running()


@pytest.mark.asyncio
async def test_postgres_bootstrap_lifespan_calls_ensure_postgres_running():
    from fast_domain.db.bootstrap import postgres_bootstrap_lifespan

    app = FastAPI()
    with patch("fast_domain.db.bootstrap.ensure_postgres_running") as ensure:
        async with postgres_bootstrap_lifespan(app):
            ensure.assert_called_once()
