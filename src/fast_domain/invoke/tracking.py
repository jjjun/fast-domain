"""Shared invoke task execution tracking helpers."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from types import TracebackType
from typing import Any, Callable, Mapping

from fast_domain.invoke.io_capture import capture_io
from fast_domain.invoke.manager import TaskLogManager

logger = logging.getLogger(__name__)


@dataclass
class TrackedExecutionOutcome:
    """Result of running a callable inside TaskLog and IO capture handling."""

    result: Any = None
    stdout: str = ""
    stderr: str = ""
    task_log_id: int | None = None
    error: BaseException | None = None
    error_traceback: TracebackType | None = None


def execute_with_task_log(
    *,
    task_name: str,
    task_callable: Callable[[], Any],
    task_log_manager: TaskLogManager,
    should_track: bool,
    tee: bool,
    task_log_id: int | None = None,
    task_log_id_callback: Callable[[int], None] | None = None,
    resource_keys: tuple[str, ...] = (),
    resource_policy: str | None = None,
    remote_acknowledged_completion: bool = False,
    task_log_option_json: Mapping[str, Any] | None = None,
) -> TrackedExecutionOutcome:
    """Run a callable with optional TaskLog lifecycle and IO capture.

    This helper intentionally owns only the repeated orchestration:
    create/mark-running, capture, update success/error, and finalize. Callers
    remain responsible for invoke-specific context setup and for deciding
    whether an execution error should be returned or re-raised.
    """
    active_task_log_id = task_log_id

    if active_task_log_id is not None:
        should_track = True
        if not task_log_manager.mark_running(active_task_log_id):
            raise RuntimeError(
                f"TaskLog(id={active_task_log_id}) is no longer eligible for execution"
            )
        _notify_task_log_created(task_log_id_callback, active_task_log_id)
    elif should_track:
        create_kwargs = {"resource_keys": resource_keys}
        if resource_policy is not None:
            create_kwargs["resource_policy"] = resource_policy
        if task_log_option_json is not None:
            create_kwargs["option_json"] = task_log_option_json
        active_task_log_id = task_log_manager.create(task_name, **create_kwargs)
        _notify_task_log_created(task_log_id_callback, active_task_log_id)

    with capture_io(
        tee=tee,
        max_chars=task_log_manager.max_stored_message_chars,
    ) as captured:
        try:
            result = task_callable()

            if should_track and active_task_log_id is not None:
                task_log_manager.update_success(
                    active_task_log_id,
                    captured.get_combined(),
                    result=result,
                )
                task_log_manager.record_output_truncation(
                    active_task_log_id,
                    stdout_truncated=captured.stdout.truncated,
                    stderr_truncated=captured.stderr.truncated,
                )

            return TrackedExecutionOutcome(
                result=result,
                stdout=captured.stdout.getvalue(),
                stderr=captured.stderr.getvalue(),
                task_log_id=active_task_log_id,
            )

        except BaseException as exc:
            logger.error("Task execution failed: %s", exc, exc_info=True)

            if should_track and active_task_log_id is not None:
                try:
                    task_log_manager.update_error(
                        active_task_log_id,
                        exc,
                        captured.get_combined(),
                    )
                    task_log_manager.record_output_truncation(
                        active_task_log_id,
                        stdout_truncated=captured.stdout.truncated,
                        stderr_truncated=captured.stderr.truncated,
                    )
                except Exception as update_error:
                    logger.warning(
                        "Failed to update TaskLog(id=%s) on error: %s",
                        active_task_log_id,
                        update_error,
                    )

            return TrackedExecutionOutcome(
                stdout=captured.stdout.getvalue(),
                stderr=captured.stderr.getvalue(),
                task_log_id=active_task_log_id,
                error=exc,
                error_traceback=exc.__traceback__,
            )

        finally:
            if should_track and active_task_log_id is not None:
                try:
                    task_log_manager.finalize(
                        active_task_log_id,
                        remote_acknowledged_completion=remote_acknowledged_completion,
                    )
                except Exception as finalize_error:
                    logger.warning(
                        "Failed to finalize TaskLog(id=%s): %s",
                        active_task_log_id,
                        finalize_error,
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
