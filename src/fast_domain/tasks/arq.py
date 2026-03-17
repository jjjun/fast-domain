"""Arq worker operation tasks."""

from __future__ import annotations

from fast_domain.config import config as fast_domain_config
from fast_domain.invoke import task


def _to_bool(value: str) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


@task
def worker_start(c, worker_module: str = None, cron_enabled: str = None):
    """Start an Arq worker process using configured module settings.

    Args:
        worker_module: Optional override for WorkerSettings path.
        cron_enabled: Optional override (true/false) for cron jobs.
    """
    module_path = worker_module or fast_domain_config.arq.worker_module
    env = {}

    if cron_enabled is not None:
        env["FAST_DOMAIN_ARQ_CRON_ENABLED"] = "1" if _to_bool(cron_enabled) else "0"

    if worker_module:
        env["FAST_DOMAIN_ARQ_WORKER_MODULE"] = worker_module

    print(f"Starting arq worker: {module_path}")
    if env:
        print(f"Worker env overrides: {env}")

    c.run(f"poetry run arq {module_path}", pty=False, env=env)


@task
def worker_start_cron(c, worker_module: str = None):
    """Start an Arq worker with cron enabled."""
    worker_start.body(c, worker_module=worker_module, cron_enabled="true")


@task
def worker_start_no_cron(c, worker_module: str = None):
    """Start an Arq worker with cron disabled."""
    worker_start.body(c, worker_module=worker_module, cron_enabled="false")
