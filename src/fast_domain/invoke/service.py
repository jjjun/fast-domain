"""Invoke task listing and execution services."""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Optional, List, Dict, Any

from invoke import Task, Context, Config

from fast_domain.invoke.loader import list_tasks_from_packages
from fast_domain.invoke.manager import TaskLogManager
from fast_domain.invoke.registry import get_task_registry
from fast_domain.logging import get_logger

logger = get_logger(__name__)


class TaskNotFoundError(Exception):
    """Raised when a task name cannot be resolved."""


class TaskNotApiEnabledError(Exception):
    """Raised when an API request targets a non API-enabled task."""


@dataclass
class TaskMetadata:
    name: str
    doc: Optional[str] = None
    track: bool = False
    api_enabled: bool = False
    is_running: bool = False

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "doc": self.doc,
            "track": self.track,
            "api_enabled": self.api_enabled,
            "is_running": self.is_running,
        }


@dataclass
class CronTaskMetadata:
    name: str
    doc: Optional[str] = None
    track: bool = False
    api_enabled: bool = False
    arq_cron: Optional[Dict[str, Any]] = None

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "doc": self.doc,
            "track": self.track,
            "api_enabled": self.api_enabled,
            "arq_cron": dict(self.arq_cron or {}),
        }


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
    from fast_domain.config import config
    from fast_domain.invoke.registry import _normalize_task_doc

    task_packages = config.get_arq_task_packages()
    if not task_packages:
        logger.info("No arq task packages configured. No cron-configured invoke tasks found.")
        return []

    tasks = list_tasks_from_packages(
        package_names=task_packages,
        namespace_name=config.tasks.namespace_name,
    )
    cron_tasks = [
        CronTaskMetadata(
            name=task_name,
            doc=_normalize_task_doc(task_obj),
            track=bool(getattr(task_obj, "should_track", False)),
            api_enabled=bool(getattr(task_obj, "api_enabled", False)),
            arq_cron=dict(getattr(task_obj, "arq_cron", None) or {}),
        )
        for task_name, task_obj in tasks
        if getattr(task_obj, "arq_cron", None)
    ]
    logger.info(
        "Resolved %s task package(s), scanned %s task(s), found %s cron-configured task(s)",
        len(task_packages),
        len(tasks),
        len(cron_tasks),
    )
    return cron_tasks


def get_task_by_name(task_name: str) -> Optional[Task]:
    snapshot = get_task_registry()
    return snapshot.tasks_by_name.get(task_name)


def _get_task_tracking_settings() -> Dict[str, bool]:
    from fast_domain.config import config

    return {
        "enable_tracking": bool(getattr(config.tasks, "enable_tracking", True)),
        "enable_message_logging": bool(
            getattr(config.tasks, "enable_message_logging", True)
        ),
        "check_duplicate": bool(getattr(config.tasks, "check_duplicate", True)),
        "block_without_psutil": bool(
            getattr(config.tasks, "block_without_psutil", True)
        ),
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
    stdout_capture = io.StringIO()
    stderr_capture = io.StringIO()
    task_log_id: Optional[int] = None
    should_track = False
    tracking_settings = _get_task_tracking_settings()
    task_log_manager = TaskLogManager(tracking_settings)
    kwargs = kwargs or {}

    try:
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

        try:
            context = Context(config=config, **kwargs)
        except TypeError:
            context = Context(config=config)

        import sys

        old_stdout = sys.stdout
        old_stderr = sys.stderr
        try:
            sys.stdout = stdout_capture
            sys.stderr = stderr_capture
            task.body(context)
        finally:
            sys.stdout = old_stdout
            sys.stderr = old_stderr

        if should_track and task_log_id is not None:
            task_log_manager.update_success(
                task_log_id,
                stdout_capture.getvalue() + stderr_capture.getvalue(),
            )

        return TaskExecutionResult(
            status="success",
            stdout=stdout_capture.getvalue(),
            stderr=stderr_capture.getvalue(),
            error_type="",
            error_message="",
            task_log_id=task_log_id,
        )

    except TaskNotApiEnabledError as e:
        logger.error(f"Task not API-enabled: {e}")
        raise

    except BaseException as e:
        logger.error(f"Task execution failed: {e}", exc_info=True)

        if should_track and task_log_id is not None:
            try:
                task_log_manager.update_error(
                    task_log_id,
                    e,
                    stdout_capture.getvalue() + stderr_capture.getvalue(),
                )
            except Exception as update_error:
                logger.warning(
                    f"Failed to update TaskLog(id={task_log_id}) on error: {update_error}"
                )

        return TaskExecutionResult(
            status="error",
            stdout=stdout_capture.getvalue(),
            stderr=stderr_capture.getvalue(),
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
