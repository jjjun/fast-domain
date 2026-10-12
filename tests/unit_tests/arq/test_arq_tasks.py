from unittest.mock import Mock

import pytest

from fast_domain.arq.tasks.tasks import worker_start, worker_start_no_cron


def test_worker_start_uses_configured_cron_default(monkeypatch):
    run_worker = Mock(return_value=17)
    monkeypatch.setattr("fast_domain.arq.tasks.tasks.run_worker", run_worker)

    result = worker_start.body(object())

    assert result == 17
    run_worker.assert_called_once_with(None, cron_enabled=True)


def test_worker_start_with_overrides(monkeypatch):
    run_worker = Mock()
    monkeypatch.setattr("fast_domain.arq.tasks.tasks.run_worker", run_worker)

    worker_start.body(
        object(),
        worker_module="custom.worker.WorkerSettings",
        cron_enabled="false",
    )

    run_worker.assert_called_once_with(
        "custom.worker.WorkerSettings",
        cron_enabled=False,
    )


def test_worker_start_no_cron_helper(monkeypatch):
    run_worker = Mock()
    monkeypatch.setattr("fast_domain.arq.tasks.tasks.run_worker", run_worker)

    worker_start_no_cron.body(object(), worker_module="x.y.WorkerSettings")

    run_worker.assert_called_once_with("x.y.WorkerSettings", cron_enabled=False)


def test_worker_start_rejects_invalid_cron_enabled_value(monkeypatch):
    run_worker = Mock()
    monkeypatch.setattr("fast_domain.arq.tasks.tasks.run_worker", run_worker)

    with pytest.raises(ValueError, match="cron_enabled must be a boolean value"):
        worker_start.body(object(), cron_enabled="sometimes")

    run_worker.assert_not_called()
