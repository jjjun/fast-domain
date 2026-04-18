"""Invoke task listing and execution services."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, List, Dict, Any

from invoke import Task, Context, Config

from fast_domain.invoke.io_capture import capture_io
from fast_domain.invoke.manager import TaskLogManager
from fast_domain.invoke.registry import TaskMetadata, get_task_registry
from fast_domain.logging import get_logger

logger = get_logger(__name__)


class TaskNotFoundError(Exception):
    """Raised when a task name cannot be resolved."""


class TaskNotApiEnabledError(Exception):
    """Raised when an API request targets a non API-enabled task."""


# CronTaskMetadata is now an alias for TaskMetadata (arq_cron is an optional field)
CronTaskMetadata = TaskMetadata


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


def get_api_enabled_tasks(*, include_running: bool = True) -> List[TaskMetadata]:
    snapshot = get_task_registry()
    running_names = TaskLogManager.get_running_task_names() if include_running else set()

    tasks_metadata = [
        TaskMetadata(
            name=metadata.name,
            doc=metadata.doc,
            track=metadata.track,
            api_enabled=metadata.api_enabled,
            is_running=metadata.name in running_names,
        )
        for metadata in snapshot.api_metadata
    ]

    logger.info(
        "Found %s API-enabled task(s) include_running=%s",
        len(tasks_metadata),
        include_running,
    )
    return tasks_metadata


def get_cron_configured_tasks() -> List[CronTaskMetadata]:
    snapshot = get_task_registry()
    cron_tasks = list(snapshot.cron_metadata)
    logger.info(
        "Found %s cron-configured task(s) from registry",
        len(cron_tasks),
    )
    return cron_tasks


def get_task_by_name(task_name: str) -> Optional[Task]:
    snapshot = get_task_registry()
    return snapshot.tasks_by_name.get(task_name)


def _get_task_tracking_settings() -> Dict[str, bool]:
    from fast_domain.config import config

    return {
        "enable_tracking": config.tasks.enable_tracking,
        "enable_message_logging": config.tasks.enable_message_logging,
        "check_duplicate": config.tasks.check_duplicate,
        "block_without_psutil": config.tasks.block_without_psutil,
    }


def execute_invoke_task(task_name: str, **kwargs) -> TaskExecutionResult:
    task = get_task_by_name(task_name)
    if task is None:
        raise TaskNotFoundError(f"Task '{task_name}' not found")

    return execute_task_object(
        task,
        task_name=task_name,
        kwargs=kwargs,
        require_api_enabled=True,
        tracking_mode="api",
    )


def execute_task_object(
    task: Task,
    *,
    task_name: str,
    kwargs: Optional[dict[str, Any]] = None,
    require_api_enabled: bool,
    tracking_mode: str,
) -> TaskExecutionResult:
    task_log_id: Optional[int] = None
    should_track = False
    tracking_settings = _get_task_tracking_settings()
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

    if should_track:
        task_log_id = task_log_manager.create(task_name)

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

            return TaskExecutionResult(
                status="success",
                stdout=captured.stdout.getvalue(),
                stderr=captured.stderr.getvalue(),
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

            return TaskExecutionResult(
                status="error",
                stdout=captured.stdout.getvalue(),
                stderr=captured.stderr.getvalue(),
                error_type=type(e).__name__,
                error_message=str(e),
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
