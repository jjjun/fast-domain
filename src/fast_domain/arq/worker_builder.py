from __future__ import annotations

import datetime
import importlib
import logging
import os

from arq import cron
from arq.worker import func as arq_func
from basekit.discovery import DiscoveryFailure

from fast_domain.arq.invoke_bridge import (
    create_invoke_cron_task,
    register_invoke_task_crons,
    register_invoke_task_jobs,
    register_invoke_task_random,
    resolve_invoke_tasks,
)
from fast_domain.arq.redis_settings import build_redis_settings
from fast_domain.arq.worker_definitions import CronDefinition, JobDefinition
from fast_domain.arq.worker_registry import WorkerRegistry
from fast_domain.config import config as fast_domain_config
from fast_domain.discovery import (
    load_models_for_discovery,
    raise_discovery_failures,
)
from fast_domain.runtime_env import parse_bool_env, parse_float_env

logger = logging.getLogger(__name__)

ARQ_CRON_ENABLED_ENV = "FAST_DOMAIN_ARQ_CRON_ENABLED"
# Unset by default so production keeps arq's own 0.5s poll_delay. The runtime E2E
# harness (_e2e_process.start_worker) sets this to give its managed worker a designed,
# documented margin over the script's request/read/cancel round trip instead of an
# accidental one (fast-domain#329).
ARQ_POLL_DELAY_ENV = "FAST_DOMAIN_ARQ_POLL_DELAY_SECONDS"


def _ensure_models_loaded_for_arq_worker() -> list[DiscoveryFailure]:
    return load_models_for_discovery(context="arq_worker", logger=logger)


def load_arq_definition_modules(module_names: list[str]) -> list:
    return [importlib.import_module(module_name) for module_name in module_names]


def build_registry(
    module_names: list[str] | None = None,
    task_package_names: list[str] | None = None,
) -> WorkerRegistry:
    """Build the worker registry from arq definitions and invoke cron tasks.

    Override semantics are intentionally asymmetric:

    - `module_names=None`
      - use `config.get_arq_definition_packages()`
    - `module_names` is any explicit list, including `[]`
      - use that list as-is
    - `task_package_names=None` with `module_names=None`
      - use `config.get_arq_task_packages()`
    - `task_package_names=None` with explicit `module_names`
      - do not auto-resolve task packages
    - `task_package_names` is any explicit list, including `[]`
      - use that list as-is

    This keeps production default behavior simple while allowing tests to opt out
    of invoke cron auto-registration when they only want to exercise arq_defs loading.
    """
    discovery_failures = _ensure_models_loaded_for_arq_worker()
    registry = WorkerRegistry()
    resolved_module_names = (
        module_names
        if module_names is not None
        else fast_domain_config.get_arq_definition_packages()
    )
    for module in load_arq_definition_modules(resolved_module_names):
        register = getattr(module, "register_arq", None)
        if register is None:
            logger.debug("Skipping %s because register_arq() is not defined", module.__name__)
            continue
        register(registry)
    resolved_task_package_names = (
        task_package_names
        if task_package_names is not None
        # Explicit module overrides are commonly used by tests that want only
        # arq_defs loading without the default invoke cron auto-registration.
        else ([] if module_names is not None else fast_domain_config.get_arq_task_packages())
    )
    if fast_domain_config.discovery_strict:
        resolved_tasks = resolve_invoke_tasks(
            package_names=resolved_task_package_names,
            discovery_failures=discovery_failures,
        )
        register_invoke_task_crons(
            registry,
            tasks=resolved_tasks,
            discovery_failures=discovery_failures,
        )
    else:
        resolved_tasks = resolve_invoke_tasks(package_names=resolved_task_package_names)
        register_invoke_task_crons(registry, tasks=resolved_tasks)
    if fast_domain_config.tasks.enable_stale_task_reconciliation:
        _register_stale_task_reconciliation_cron(registry)
    if fast_domain_config.discovery_strict:
        register_invoke_task_random(
            registry,
            tasks=resolved_tasks,
            discovery_failures=discovery_failures,
        )
    else:
        register_invoke_task_random(registry, tasks=resolved_tasks)
    register_invoke_task_jobs(
        registry,
        tasks=resolved_tasks,
    )
    if fast_domain_config.discovery_strict:
        raise_discovery_failures(discovery_failures)
    return registry


def _register_stale_task_reconciliation_cron(registry: WorkerRegistry) -> None:
    from fast_domain.invoke.tasks.tasks import reconcile_stale_task_logs

    registry.cron(
        create_invoke_cron_task(
            "tasks.reconcile-stale-task-logs",
            reconcile_stale_task_logs,
        ),
        name="tasks.reconcile-stale-task-logs",
        minute=set(range(0, 60, 5)),
        invoke_task_name="tasks.reconcile-stale-task-logs",
    )


def build_worker_settings(
    module_names: list[str] | None = None,
    task_package_names: list[str] | None = None,
) -> type:
    registry = build_registry(module_names, task_package_names)
    cron_enabled = _worker_launch_cron_enabled()
    poll_delay_override = _worker_poll_delay_override()

    class WorkerSettings:
        functions = _build_functions(
            registry.jobs,
            registry.cron_jobs,
            cron_enabled=cron_enabled,
        )
        cron_jobs = _build_cron_jobs(registry.cron_jobs, cron_enabled=cron_enabled)
        redis_settings = build_redis_settings()
        timezone = datetime.timezone.utc
        on_startup = _errorlog_worker_startup if fast_domain_config.errorlog.enable else None
        on_shutdown = _errorlog_worker_shutdown if fast_domain_config.errorlog.enable else None
        # Without this, arq never checks its abort_jobs marker, so
        # youtube_download_orchestrator._abort_arq_job() can never succeed
        # (fast-domain#329).
        allow_abort_jobs = True
        if poll_delay_override is not None:
            poll_delay = poll_delay_override

    return WorkerSettings


async def _errorlog_worker_startup(ctx: dict) -> None:
    from fast_domain.errorlog.capture import install_errorlog_logging

    ctx["fast_domain_errorlog_logging"] = install_errorlog_logging(
        fast_domain_config.errorlog
    )


async def _errorlog_worker_shutdown(ctx: dict) -> None:
    logging_capture = ctx.pop("fast_domain_errorlog_logging", None)
    if logging_capture is not None:
        logging_capture.stop()


def _build_functions(
    jobs: list[JobDefinition],
    cron_jobs: list[CronDefinition],
    *,
    cron_enabled: bool,
) -> list:
    functions: list = []
    names: set[str] = set()

    for job in jobs:
        if job.scheduled_origin and not cron_enabled:
            continue
        functions.append(_build_arq_function(job))
        names.add(job.name)

    if not cron_enabled:
        return functions

    for cron_job in cron_jobs:
        if cron_job.name in names:
            continue
        functions.append(_build_arq_function(cron_job))
        names.add(cron_job.name)

    return functions


def _build_arq_function(job: JobDefinition | CronDefinition):
    return arq_func(
        job.func,
        name=job.name,
        timeout=job.timeout,
        max_tries=job.max_tries,
    )


def _worker_launch_cron_enabled() -> bool:
    raw_value = os.getenv(ARQ_CRON_ENABLED_ENV)
    if raw_value is None:
        return True

    return parse_bool_env(ARQ_CRON_ENABLED_ENV, raw_value)


def _worker_poll_delay_override() -> float | None:
    raw_value = os.getenv(ARQ_POLL_DELAY_ENV)
    if raw_value is None:
        return None

    return parse_float_env(ARQ_POLL_DELAY_ENV, raw_value)


def _build_cron_jobs(
    cron_jobs: list[CronDefinition],
    *,
    cron_enabled: bool,
) -> list:
    if not cron_enabled:
        return []

    return [
        cron(
            cron_job.func,
            name=cron_job.name,
            hour=cron_job.hour,
            minute=cron_job.minute,
            timeout=cron_job.timeout,
            max_tries=cron_job.max_tries,
        )
        for cron_job in cron_jobs
    ]
