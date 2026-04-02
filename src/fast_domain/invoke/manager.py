"""TaskLogManager: Unified TaskLog management for CLI and API execution paths"""
import logging
import traceback
from typing import Dict, Optional

from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from fast_domain.invoke.models import TaskLog
from fast_domain.invoke.repository import TaskLogRepository

try:
    import psutil
except ImportError:
    psutil = None

logger = logging.getLogger(__name__)


class TaskAlreadyRunningError(Exception):
    """Task is already running"""

    pass


class TaskLogManager:
    """Unified TaskLog management for CLI and API execution.

    This class centralizes TaskLog creation, update, and finalization logic
    that was previously duplicated in executor.py and service.py.

    Usage example:
        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)
        task_log_id = manager.create(task_name)
        try:
            # execute task
            manager.update_success(task_log_id, output)
        except Exception as e:
            manager.update_error(task_log_id, e, output)
        finally:
            manager.finalize(task_log_id)
    """

    def __init__(self, settings: Dict[str, bool]):
        """Initialize TaskLogManager with settings.

        Args:
            settings: Dictionary with keys:
                - enable_tracking: Enable task tracking (default: True)
                - enable_message_logging: Log message output (default: True)
                - check_duplicate: Check for duplicate running tasks (default: True)
                - block_without_psutil: Block execution if psutil not available (default: True)
        """
        self.enable_tracking = settings.get("enable_tracking", True)
        self.enable_message_logging = settings.get("enable_message_logging", True)
        self.check_duplicate = settings.get("check_duplicate", True)
        self.block_without_psutil = settings.get("block_without_psutil", True)

    def create(self, task_name: str) -> int:
        """Create TaskLog and return its ID.

        Args:
            task_name: Name of the task

        Returns:
            int: ID of created TaskLog

        Raises:
            TaskAlreadyRunningError: If task is already running and check_duplicate=True
        """
        try:
            with self._get_db_session() as session:
                repo = TaskLogRepository(session=session)

                # Check for duplicate running task
                if self.check_duplicate:
                    prev_log = repo.get_latest_by_task_name(task_name)

                    if prev_log and prev_log.is_running:
                        # Use psutil to verify process is really running
                        if psutil is not None:
                            try:
                                process = psutil.Process(prev_log.pid)
                                if process.is_running():
                                    raise TaskAlreadyRunningError(
                                        f"Task '{task_name}' is already running (PID: {prev_log.pid})"
                                    )
                            except (psutil.NoSuchProcess, ProcessLookupError):
                                # Process doesn't exist, mark as not running
                                prev_log.is_running = False
                        else:
                            message = (
                                f"psutil not installed. Cannot check if task '{task_name}' "
                                "is really running because previous log is marked as running."
                            )
                            if self.block_without_psutil:
                                raise TaskAlreadyRunningError(message)
                            logger.warning(
                                message + " Proceeding because block_without_psutil=False."
                            )

                # Create new TaskLog
                task_log = repo.create_task_log(task_name)
                return task_log.id

        except OperationalError:
            # Table doesn't exist, create it
            with self._get_db_session() as session:
                TaskLog.__table__.create(bind=session.bind, checkfirst=True)

            # Retry
            with self._get_db_session() as session:
                repo = TaskLogRepository(session=session)
                task_log = repo.create_task_log(task_name)
                return task_log.id

    def update_success(self, task_log_id: int, message: str) -> None:
        """Update TaskLog on successful execution.

        Args:
            task_log_id: ID of the TaskLog
            message: Output message from task execution
        """
        if not self.enable_message_logging or not message:
            return

        with self._get_db_session() as session:
            repo = TaskLogRepository(session=session)
            log = repo.get_by_id(task_log_id)
            if log:
                log.message = message

    def update_error(
        self, task_log_id: int, exception: BaseException, message: str
    ) -> None:
        """Update TaskLog on failed execution.

        Args:
            task_log_id: ID of the TaskLog
            exception: Exception that was raised
            message: Output message from task execution
        """
        error_type = type(exception).__name__
        tb_message = traceback.format_exc()
        message_content = message if self.enable_message_logging else ""

        with self._get_db_session() as session:
            repo = TaskLogRepository(session=session)
            log = repo.get_by_id(task_log_id)
            if log:
                log.error_type = error_type
                log.message = message_content
                option_json = log.option_json or {}
                option_json["traceback"] = tb_message
                log.option_json = option_json

        logger.error(f"Task failed: {error_type}")

    def finalize(self, task_log_id: int) -> None:
        """Mark task as no longer running.

        Args:
            task_log_id: ID of the TaskLog
        """
        with self._get_db_session() as session:
            repo = TaskLogRepository(session=session)
            log = repo.get_by_id(task_log_id)
            if log:
                log.is_running = False

    @staticmethod
    def get_running_task_names() -> set:
        """Return a set of task names whose processes are verified to be still running.

        For performance, this checks only the latest running log per task name,
        then validates the process via psutil and clears stale flags automatically.

        Returns:
            set: Set of task names confirmed as still running
        """
        try:
            with TaskLogManager._get_db_session() as session:
                latest_running_ids = (
                    select(func.max(TaskLog.id).label("id"))
                    .where(TaskLog.is_running.is_(True))
                    .group_by(TaskLog.task_name)
                )

                logs = (
                    session.query(TaskLog)
                    .filter(TaskLog.id.in_(latest_running_ids))
                    .all()
                )

                running_names = set()
                for log in logs:
                    if psutil is not None:
                        try:
                            process = psutil.Process(log.pid)
                            if process.is_running():
                                running_names.add(log.task_name)
                            else:
                                log.is_running = False  # stale: process finished normally
                        except (psutil.NoSuchProcess, ProcessLookupError):
                            log.is_running = False  # stale: process no longer exists
                    else:
                        # Without psutil, trust the DB state as-is
                        running_names.add(log.task_name)

                return running_names
        except Exception:
            return set()

    @staticmethod
    def _get_db_session():
        """Get a database session context manager.

        Uses repom's global database manager to ensure test and runtime
        share the same configured engine.
        """
        from repom.database import get_reusable_sync_transaction

        return get_reusable_sync_transaction()
