"""Invoke task listing and execution services."""

from __future__ import annotations

import asyncio
import inspect
import os
import signal
import threading
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from invoke import Config, Context, Task
from starlette.concurrency import run_in_threadpool

from fast_domain import get_fast_domain_logger
from fast_domain.config import config
from fast_domain.invoke.execution_parameters import normalize_task_execution_parameters
from fast_domain.invoke.manager import (
    DEFAULT_MAX_STORED_MESSAGE_CHARS,
    TaskLogManager,
    normalize_max_stored_message_chars,
    sanitize_task_message,
)
from fast_domain.invoke.metadata import TaskMetadata
from fast_domain.invoke.models import TaskStatus
from fast_domain.invoke.registry import (
    TaskRegistryNotReadyError,
    get_task_registry,
    refresh_task_registry,
)
from fast_domain.invoke.tracking import execute_with_task_log
from fast_domain.redaction import redact_sensitive_text

logger = get_fast_domain_logger(__name__)


async def _run_async_task_body(task_body: Callable[..., Any], *args, **kwargs) -> Any:
    """Run an async task body and deliver subprocess termination as cancellation."""
    loop = asyncio.get_running_loop()
    current_task = asyncio.current_task()
    signal_handler_installed = False
    previous_signal_handler = None
    cancellation_signal = signal.SIGBREAK if os.name == "nt" else signal.SIGTERM

    if current_task is not None:
        try:
            if os.name == "nt":
                previous_signal_handler = signal.signal(
                    cancellation_signal,
                    lambda *_: loop.call_soon_threadsafe(current_task.cancel),
                )
            else:
                loop.add_signal_handler(cancellation_signal, current_task.cancel)
            signal_handler_installed = True
        except (NotImplementedError, OSError, RuntimeError, ValueError):
            pass

    try:
        return await task_body(*args, **kwargs)
    finally:
        if signal_handler_installed:
            if os.name == "nt":
                signal.signal(cancellation_signal, previous_signal_handler)
            else:
                loop.remove_signal_handler(cancellation_signal)


class TaskNotFoundError(Exception):
    """Raised when a task name cannot be resolved."""


class TaskNotApiEnabledError(Exception):
    """Raised when an API request targets a non API-enabled task."""


class SyncTaskConcurrencyLimitError(Exception):
    """Raised when the synchronous task execution quota is exhausted."""


TaskMetadataPayload = Dict[str, Any]
_sync_execution_lock = threading.Lock()
_active_sync_executions = 0


@dataclass
class TaskExecutionResult:
    status: str
    stdout: str = ""
    stderr: str = ""
    error_type: str = ""
    error_message: str = ""
    task_log_id: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "error_type": self.error_type,
            "error_message": self.error_message,
            "task_log_id": self.task_log_id,
        }


def _copy_task_metadata_payload(payload: TaskMetadataPayload) -> TaskMetadataPayload:
    copied = dict(payload)

    parameters = copied.get("parameters")
    if isinstance(parameters, list):
        copied["parameters"] = [
            dict(parameter) if isinstance(parameter, dict) else parameter
            for parameter in parameters
        ]

    for schedule_field in ("arq_cron", "arq_random"):
        schedule = copied.get(schedule_field)
        if isinstance(schedule, dict):
            copied[schedule_field] = deepcopy(schedule)

    return copied


def get_api_enabled_task_payloads(
    *,
    include_running: bool = True,
) -> List[TaskMetadataPayload]:
    snapshot = get_task_registry()
    running_names = (
        TaskLogManager.get_running_task_names() if include_running else set()
    )

    tasks_payload = [
        _copy_task_metadata_payload(payload)
        for payload in snapshot.api_metadata_payload
    ]

    if include_running:
        for payload in tasks_payload:
            payload["is_running"] = payload["name"] in running_names

    logger.info(
        "Found %s API-enabled task payload(s) include_running=%s",
        len(tasks_payload),
        include_running,
    )
    return tasks_payload


def get_cron_configured_tasks() -> List[TaskMetadata]:
    try:
        snapshot = get_task_registry()
    except TaskRegistryNotReadyError:
        logger.info("Task registry not ready; building snapshot for cron task listing")
        snapshot = refresh_task_registry()
    cron_tasks = list(snapshot.cron_metadata)
    logger.info(
        "Found %s cron-configured task(s) from registry",
        len(cron_tasks),
    )
    return cron_tasks


def get_task_by_name(task_name: str) -> Optional[Task]:
    snapshot = get_task_registry()
    return snapshot.tasks_by_name.get(task_name)


def get_task_tracking_settings() -> Dict[str, Any]:
    return {
        "enable_tracking": config.tasks.enable_tracking,
        "enable_message_logging": config.tasks.enable_message_logging,
        "max_stored_message_chars": config.tasks.max_stored_message_chars,
        "check_duplicate": config.tasks.check_duplicate,
        "block_without_psutil": config.tasks.block_without_psutil,
    }


def execute_invoke_task(task_name: str, **kwargs) -> TaskExecutionResult:
    task = get_task_by_name(task_name)
    if task is None:
        raise TaskNotFoundError(f"Task '{task_name}' not found")

    normalized_kwargs = normalize_task_execution_parameters(task, kwargs)

    return execute_task_object(
        task,
        task_name=task_name,
        kwargs=normalized_kwargs,
        require_api_enabled=True,
        tracking_mode="api",
    )


async def execute_invoke_task_in_subprocess(
    task_name: str,
    **kwargs,
) -> TaskExecutionResult:
    from fast_domain.invoke.subprocess_runner import execute_task_in_subprocess

    task = get_task_by_name(task_name)
    if task is None:
        raise TaskNotFoundError(f"Task '{task_name}' not found")

    if not getattr(task, "api_enabled", False):
        raise TaskNotApiEnabledError(
            f"Task '{task_name}' is not API-enabled (api_enabled=False)"
        )

    normalized_kwargs = normalize_task_execution_parameters(task, kwargs)

    max_concurrency = max(1, int(config.tasks.sync_max_concurrency))
    _acquire_sync_execution_slot(max_concurrency)
    try:
        return await execute_task_in_subprocess(
            task,
            task_name=task_name,
            kwargs=normalized_kwargs,
            require_api_enabled=True,
            tracking_mode="api",
            timeout_seconds=config.tasks.sync_timeout_seconds,
        )
    finally:
        _release_sync_execution_slot()


def _acquire_sync_execution_slot(max_concurrency: int) -> None:
    global _active_sync_executions

    with _sync_execution_lock:
        if _active_sync_executions >= max_concurrency:
            raise SyncTaskConcurrencyLimitError(
                f"Synchronous task concurrency limit reached ({max_concurrency})"
            )
        _active_sync_executions += 1


def _release_sync_execution_slot() -> None:
    global _active_sync_executions

    with _sync_execution_lock:
        _active_sync_executions -= 1


async def enqueue_invoke_task(task_name: str, **kwargs) -> Dict[str, Any]:
    """Enqueue an invoke task as an arq job."""
    return await _enqueue_invoke_task(
        task_name,
        task_kwargs=kwargs,
        allow_duplicate_task_log=False,
    )


async def enqueue_invoke_task_allowing_duplicate_task_log(
    task_name: str,
    **kwargs,
) -> Dict[str, Any]:
    """Enqueue an item-scoped invoke task without task-name duplicate blocking."""
    return await _enqueue_invoke_task(
        task_name,
        task_kwargs=kwargs,
        allow_duplicate_task_log=True,
    )


async def _enqueue_invoke_task(
    task_name: str,
    *,
    task_kwargs: dict[str, Any],
    allow_duplicate_task_log: bool,
) -> Dict[str, Any]:
    """Enqueue an invoke task as an arq job.

    Creates a TaskLog with status=queued, then enqueues the job.

    Returns:
        dict with task_log_id, arq_job_id, and status

    Raises:
        TaskNotFoundError: If the task does not exist
        TaskNotApiEnabledError: If the task is not API-enabled
    """
    from fast_domain.arq.dependencies import get_redis_pool
    from fast_domain.arq.invoke_bridge import get_invoke_job_name

    task = get_task_by_name(task_name)
    if task is None:
        raise TaskNotFoundError(f"Task '{task_name}' not found")

    if not getattr(task, "api_enabled", False):
        raise TaskNotApiEnabledError(
            f"Task '{task_name}' is not API-enabled (api_enabled=False)"
        )
    if allow_duplicate_task_log and not getattr(task, "item_scoped", False):
        raise ValueError(
            f"Task '{task_name}' is not item-scoped and cannot bypass duplicate TaskLog checks"
        )

    task_kwargs = normalize_task_execution_parameters(task, task_kwargs)

    tracking_settings = get_task_tracking_settings()
    if allow_duplicate_task_log:
        tracking_settings = {**tracking_settings, "check_duplicate": False}
    task_log_manager = TaskLogManager(tracking_settings)

    create_kwargs = {
        "status": TaskStatus.queued.value,
        "resource_keys": tuple(getattr(task, "resource_keys", ())),
    }
    if getattr(task, "resource_policy", None) == "remote_fail_closed":
        create_kwargs["resource_policy"] = "remote_fail_closed"
    task_log_id = await run_in_threadpool(
        task_log_manager.create,
        task_name,
        **create_kwargs,
    )

    try:
        redis = await get_redis_pool()
        job = await redis.enqueue_job(
            get_invoke_job_name(task_name),
            task_log_id=task_log_id,
            kwargs=task_kwargs or None,
        )
    except Exception as exc:
        try:
            await run_in_threadpool(task_log_manager.update_error, task_log_id, exc, "")
            await run_in_threadpool(task_log_manager.finalize, task_log_id)
        except Exception as log_error:
            logger.warning(
                "Failed to mark TaskLog(id=%s) after enqueue failure: %s",
                task_log_id,
                log_error,
            )
        raise

    if job:
        await run_in_threadpool(
            task_log_manager.set_arq_job_id,
            task_log_id,
            job.job_id,
        )

    return {
        "task_log_id": task_log_id,
        "arq_job_id": job.job_id if job else "",
        "status": TaskStatus.queued.value,
    }


def execute_task_object(
    task: Task,
    *,
    task_name: str,
    kwargs: Optional[dict[str, Any]] = None,
    require_api_enabled: bool,
    tracking_mode: str,
    task_log_id: Optional[int] = None,
    task_log_id_callback: Callable[[int], None] | None = None,
    task_log_option_json: dict[str, Any] | None = None,
) -> TaskExecutionResult:
    """Execute an invoke task synchronously.

    Args:
        task: The invoke Task object
        task_name: Task name
        kwargs: Parameters for the task
        require_api_enabled: Whether to check api_enabled flag
        tracking_mode: "api" or "task"
        task_log_id: Pre-created TaskLog ID (used by arq worker).
                     If provided, skips TaskLog creation and uses this ID.
        task_log_id_callback: Optional callback called after a TaskLog ID is known.
    """
    resource_keys = tuple(getattr(task, "resource_keys", ()))
    resource_policy = getattr(task, "resource_policy", None)
    if resource_policy != "remote_fail_closed":
        resource_policy = None
    remote_acknowledged_completion = getattr(
        task, "remote_resource_acknowledged_completion", False
    )
    should_track = False
    tracking_settings = get_task_tracking_settings()
    task_log_manager = TaskLogManager(tracking_settings)
    kwargs = kwargs or {}

    if require_api_enabled and not getattr(task, "api_enabled", False):
        raise TaskNotApiEnabledError(
            f"Task '{task_name}' is not API-enabled (api_enabled=False)"
        )

    if tracking_mode == "api":
        should_track = bool(tracking_settings["enable_tracking"]) or bool(resource_keys)
    else:
        should_track = bool(tracking_settings["enable_tracking"]) and bool(
            getattr(task, "should_track", False)
        ) or bool(resource_keys)

    config = Config()
    context = Context(config=config)

    def run_task_body():
        if inspect.iscoroutinefunction(task.body):
            return asyncio.run(_run_async_task_body(task.body, context, **kwargs))
        return task.body(context, **kwargs)

    outcome = execute_with_task_log(
        task_name=task_name,
        task_callable=run_task_body,
        task_log_manager=task_log_manager,
        should_track=should_track,
        tee=False,
        task_log_id=task_log_id,
        task_log_id_callback=task_log_id_callback,
        resource_keys=resource_keys,
        resource_policy=resource_policy,
        remote_acknowledged_completion=remote_acknowledged_completion,
        task_log_option_json=task_log_option_json,
    )

    max_message_chars = normalize_max_stored_message_chars(
        tracking_settings.get(
            "max_stored_message_chars",
            DEFAULT_MAX_STORED_MESSAGE_CHARS,
        )
    )

    if outcome.error is None:
        return TaskExecutionResult(
            status="success",
            stdout=sanitize_task_message(
                outcome.stdout,
                max_message_chars,
            ),
            stderr=sanitize_task_message(
                outcome.stderr,
                max_message_chars,
            ),
            error_type="",
            error_message="",
            task_log_id=outcome.task_log_id,
        )

    return TaskExecutionResult(
        status="error",
        stdout=sanitize_task_message(
            outcome.stdout,
            max_message_chars,
        ),
        stderr=sanitize_task_message(
            outcome.stderr,
            max_message_chars,
        ),
        error_type=type(outcome.error).__name__,
        error_message=redact_sensitive_text(str(outcome.error)),
        task_log_id=outcome.task_log_id,
    )
