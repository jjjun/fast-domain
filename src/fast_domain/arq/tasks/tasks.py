"""Arq worker operation tasks."""

from __future__ import annotations

from fast_domain.arq.launcher import run_worker
from fast_domain.invoke import task
from fast_domain.runtime_env import parse_bool_env


@task
def worker_start(c, worker_module: str | None = None, cron_enabled: str | None = None):
    """Start an Arq worker process using configured module settings.

    Args:
        worker_module: Optional override for WorkerSettings path.
        cron_enabled: Optional override (true/false) for cron jobs.
            Defaults to enabled when omitted.
    """
    cron_is_enabled = cron_enabled is None or parse_bool_env(
        "cron_enabled",
        str(cron_enabled),
    )
    return run_worker(worker_module, cron_enabled=cron_is_enabled)


@task
def worker_start_no_cron(c, worker_module: str | None = None):
    """Start an Arq worker with cron disabled for emergency fallback."""
    return run_worker(worker_module, cron_enabled=False)
