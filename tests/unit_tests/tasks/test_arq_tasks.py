from unittest.mock import patch

import pytest

from fast_domain.arq.tasks.tasks import worker_start, worker_start_no_cron
from fast_domain.config import config


class DummyContext:
    def __init__(self):
        self.calls = []

    def run(self, command, pty=False, env=None):
        self.calls.append({"command": command, "pty": pty, "env": env or {}})


def test_worker_start_uses_configured_worker_module():
    ctx = DummyContext()
    original_module = config.arq.worker_module
    config.arq.worker_module = "pkg.worker.WorkerSettings"
    try:
        with patch("fast_domain.arq.tasks.tasks.ensure_redis_running") as mock_bootstrap:
            worker_start.body(ctx)
    finally:
        config.arq.worker_module = original_module

    mock_bootstrap.assert_called_once_with()
    assert ctx.calls[0]["command"] == "uv run arq pkg.worker.WorkerSettings"
    assert ctx.calls[0]["env"] == {"FAST_DOMAIN_ARQ_CRON_ENABLED": "1"}


def test_worker_start_with_overrides_sets_env():
    ctx = DummyContext()
    with patch("fast_domain.arq.tasks.tasks.ensure_redis_running") as mock_bootstrap:
        worker_start.body(
            ctx,
            worker_module="custom.worker.WorkerSettings",
            cron_enabled="true",
        )

    mock_bootstrap.assert_called_once_with()
    assert ctx.calls[0]["command"] == "uv run arq custom.worker.WorkerSettings"
    assert ctx.calls[0]["env"] == {
        "FAST_DOMAIN_ARQ_CRON_ENABLED": "1",
        "FAST_DOMAIN_ARQ_WORKER_MODULE": "custom.worker.WorkerSettings",
    }


def test_worker_start_no_cron_helper():
    ctx_false = DummyContext()
    with patch("fast_domain.arq.tasks.tasks.ensure_redis_running") as mock_bootstrap:
        worker_start_no_cron.body(ctx_false, worker_module="x.y.WorkerSettings")
    mock_bootstrap.assert_called_once_with()
    assert ctx_false.calls[0]["env"]["FAST_DOMAIN_ARQ_CRON_ENABLED"] == "0"


def test_worker_start_rejects_invalid_cron_enabled_value():
    ctx = DummyContext()

    with pytest.raises(ValueError, match="cron_enabled must be a boolean value"):
        worker_start.body(ctx, cron_enabled="sometimes")

    assert ctx.calls == []


def test_worker_start_rejects_malformed_worker_module_before_bootstrap():
    ctx = DummyContext()

    with patch("fast_domain.arq.tasks.tasks.ensure_redis_running") as mock_bootstrap:
        with pytest.raises(
            ValueError, match="worker_module must be a dotted Python path"
        ):
            worker_start.body(ctx, worker_module="pkg.worker; echo unsafe")

    mock_bootstrap.assert_not_called()
    assert ctx.calls == []


def test_worker_start_rejects_malformed_configured_worker_module():
    ctx = DummyContext()
    original_module = config.arq.worker_module
    config.arq.worker_module = "pkg.worker && echo unsafe"
    try:
        with patch(
            "fast_domain.arq.tasks.tasks.ensure_redis_running"
        ) as mock_bootstrap:
            with pytest.raises(
                ValueError, match="worker_module must be a dotted Python path"
            ):
                worker_start.body(ctx)
    finally:
        config.arq.worker_module = original_module

    mock_bootstrap.assert_not_called()
    assert ctx.calls == []


def test_worker_start_does_not_run_arq_when_bootstrap_fails():
    ctx = DummyContext()

    with patch(
        "fast_domain.arq.tasks.tasks.ensure_redis_running",
        side_effect=RuntimeError("bootstrap failed"),
    ):
        with pytest.raises(RuntimeError, match="bootstrap failed"):
            worker_start.body(ctx)

    assert ctx.calls == []
