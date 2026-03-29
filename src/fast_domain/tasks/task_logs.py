"""Backward-compatible TaskLog cleanup task exports."""

from fast_domain.invoke.tasks.task_logs import _cleanup_task_logs, cleanup_task_logs

__all__ = ["_cleanup_task_logs", "cleanup_task_logs"]
