"""Arq worker operation tasks."""

from __future__ import annotations

import re

from fast_domain.arq.bootstrap import ensure_redis_running
from fast_domain.config import config as fast_domain_config
from fast_domain.invoke import task
from fast_domain.runtime_env import parse_bool_env

_WORKER_MODULE_PATTERN = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)+$"
)


def _validate_worker_module(module_path: str | None) -> str:
    if not isinstance(module_path, str) or not _WORKER_MODULE_PATTERN.fullmatch(
        module_path
    ):
        raise ValueError(
            "worker_module must be a dotted Python path like "
            "'fast_domain.arq.worker.WorkerSettings'"
        )
    return module_path


@task
def worker_start(c, worker_module: str | None = None, cron_enabled: str | None = None):
    """Start an Arq worker process using configured module settings.

    Args:
        worker_module: Optional override for WorkerSettings path.
        cron_enabled: Optional override (true/false) for cron jobs.
            Defaults to enabled when omitted.
    """
    module_path = _validate_worker_module(
        worker_module or fast_domain_config.arq.worker_module
    )
    env = {}

    env["FAST_DOMAIN_ARQ_CRON_ENABLED"] = (
        "1"
        if cron_enabled is None or parse_bool_env("cron_enabled", str(cron_enabled))
        else "0"
    )

    if worker_module:
        env["FAST_DOMAIN_ARQ_WORKER_MODULE"] = worker_module

    ensure_redis_running()

    print(f"Starting arq worker: {module_path}")
    if env:
        print(f"Worker env overrides: {env}")

    c.run(f"uv run arq {module_path}", pty=False, env=env)


@task
def worker_start_no_cron(c, worker_module: str | None = None):
    """Start an Arq worker with cron disabled for emergency fallback."""
    worker_start.body(c, worker_module=worker_module, cron_enabled="false")
