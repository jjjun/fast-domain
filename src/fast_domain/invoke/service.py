"""Invoke task listing and execution services."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from basekit.logging import get_logger
from invoke import Config, Context, Task
from starlette.concurrency import run_in_threadpool

from fast_domain.config import config
from fast_domain.invoke.execution_parameters import normalize_task_execution_parameters
from fast_domain.invoke.io_capture import capture_io
from fast_domain.invoke.manager import (
    DEFAULT_MAX_STORED_MESSAGE_CHARS,
    TaskLogManager,
    normalize_max_stored_message_chars,
    redact_sensitive_text,
    sanitize_task_message,
)
from fast_domain.invoke.metadata import TaskMetadata
from fast_domain.invoke.models import TaskStatus
from fast_domain.invoke.registry import (
    TaskRegistryNotReadyError,
    build_task_registry,
    get_task_registry,
)

logger = get_logger(
    __name__.removeprefix("fast_domain."),
    logger_name="fast_domain",
    log_file_path=config.log_file_path,
    sqlalchemy_echo=getattr(config, "enable_sqlalchemy_echo", False),
    sqlalchemy_echo_level=getattr(config, "sqlalchemy_echo_level", "INFO"),
)


class TaskNotFoundError(Exception):
    """Raised when a task name cannot be resolved."""


class TaskNotApiEnabledError(Exception):
    """Raised when an API request targets a non API-enabled task."""


TaskMetadataPayload = Dict[str, Any]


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
        snapshot = build_task_registry()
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
    from fast_domain.config import config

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

    return await execute_task_in_subprocess(
        task,
        task_name=task_name,
        kwargs=normalized_kwargs,
        require_api_enabled=True,
        tracking_mode="api",
    )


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

    task_log_id = await run_in_threadpool(
        task_log_manager.create,
        task_name,
        status=TaskStatus.queued.value,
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
    should_track = False
    tracking_settings = get_task_tracking_settings()
    task_log_manager = TaskLogManager(tracking_settings)
    kwargs = kwargs or {}

    if require_api_enabled and not getattr(task, "api_enabled", False):
        raise TaskNotApiEnabledError(
            f"Task '{task_name}' is not API-enabled (api_enabled=False)"
        )

    if tracking_mode == "api":
        should_track = bool(tracking_settings["enable_tracking"])
    else:
        should_track = bool(tracking_settings["enable_tracking"]) and bool(
            getattr(task, "should_track", False)
        )

    # Use pre-created task_log_id if passed (arq worker path),
    # otherwise create a new one
    if task_log_id is not None:
        should_track = True
        task_log_manager.mark_running(task_log_id)
        _notify_task_log_created(task_log_id_callback, task_log_id)
    elif should_track:
        task_log_id = task_log_manager.create(task_name)
        _notify_task_log_created(task_log_id_callback, task_log_id)

    config = Config()
    context = Context(config=config)

    with capture_io(tee=False) as captured:
        try:
            task.body(context, **kwargs)

            if should_track and task_log_id is not None:
                task_log_manager.update_success(
                    task_log_id,
                    captured.get_combined(),
                )

            max_message_chars = normalize_max_stored_message_chars(
                tracking_settings.get(
                    "max_stored_message_chars",
                    DEFAULT_MAX_STORED_MESSAGE_CHARS,
                )
            )
            return TaskExecutionResult(
                status="success",
                stdout=sanitize_task_message(
                    captured.stdout.getvalue(),
                    max_message_chars,
                ),
                stderr=sanitize_task_message(
                    captured.stderr.getvalue(),
                    max_message_chars,
                ),
                error_type="",
                error_message="",
                task_log_id=task_log_id,
            )

        except BaseException as e:
            logger.error(f"Task execution failed: {e}", exc_info=True)

            if should_track and task_log_id is not None:
                try:
                    task_log_manager.update_error(
                        task_log_id,
                        e,
                        captured.get_combined(),
                    )
                except Exception as update_error:
                    logger.warning(
                        f"Failed to update TaskLog(id={task_log_id}) on error: {update_error}"
                    )

            max_message_chars = normalize_max_stored_message_chars(
                tracking_settings.get(
                    "max_stored_message_chars",
                    DEFAULT_MAX_STORED_MESSAGE_CHARS,
                )
            )
            return TaskExecutionResult(
                status="error",
                stdout=sanitize_task_message(
                    captured.stdout.getvalue(),
                    max_message_chars,
                ),
                stderr=sanitize_task_message(
                    captured.stderr.getvalue(),
                    max_message_chars,
                ),
                error_type=type(e).__name__,
                error_message=redact_sensitive_text(str(e)),
                task_log_id=task_log_id,
            )

        finally:
            if should_track and task_log_id is not None:
                try:
                    task_log_manager.finalize(task_log_id)
                except Exception as finalize_error:
                    logger.warning(
                        f"Failed to finalize TaskLog(id={task_log_id}): {finalize_error}"
                    )


def _notify_task_log_created(
    callback: Callable[[int], None] | None,
    task_log_id: int,
) -> None:
    if callback is None:
        return

    try:
        callback(task_log_id)
    except Exception as exc:
        logger.warning(
            "Failed to notify TaskLog(id=%s) creation: %s",
            task_log_id,
            exc,
        )
