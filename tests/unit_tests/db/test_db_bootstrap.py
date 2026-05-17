"""Unit tests for PostgreSQL Docker bootstrap."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import FastAPI


def _fake_fast_domain_config(*, auto_start: bool = True, timeout: int = 30):
    return SimpleNamespace(
        db=SimpleNamespace(
            postgres_docker_auto_start=auto_start,
            postgres_docker_start_timeout=timeout,
        )
    )


def _fake_repom_config(*, db_type: str = "postgres"):
    return SimpleNamespace(db_type=db_type)


def _patch_configs(
    monkeypatch,
    *,
    auto_start: bool = True,
    db_type: str = "postgres",
    timeout: int = 30,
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
        _fake_repom_config(db_type=db_type),
    )
    return bootstrap


def test_ensure_postgres_running_disabled_when_auto_start_false(monkeypatch):
    bootstrap = _patch_configs(monkeypatch, auto_start=False)

    with patch("repom.postgres.manage.ensure_running") as ensure_running:
        bootstrap.ensure_postgres_running()

    ensure_running.assert_not_called()


def test_ensure_postgres_running_skips_non_postgres_db(monkeypatch):
    bootstrap = _patch_configs(monkeypatch, db_type="sqlite")

    with patch("repom.postgres.manage.ensure_running") as ensure_running:
        bootstrap.ensure_postgres_running()

    ensure_running.assert_not_called()


def test_ensure_postgres_running_delegates_to_repom_with_configured_timeout(monkeypatch):
    bootstrap = _patch_configs(monkeypatch, timeout=45)

    with patch("repom.postgres.manage.ensure_running") as ensure_running:
        bootstrap.ensure_postgres_running()

    ensure_running.assert_called_once_with(timeout_seconds=45)


def test_ensure_postgres_running_propagates_runtime_error(monkeypatch):
    """repom.ensure_running が RuntimeError を投げたらそのまま lifespan に伝搬する"""
    bootstrap = _patch_configs(monkeypatch)

    with patch(
        "repom.postgres.manage.ensure_running",
        side_effect=RuntimeError("Failed to start PostgreSQL via Docker"),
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
