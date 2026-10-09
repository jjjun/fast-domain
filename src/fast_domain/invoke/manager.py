"""TaskLogManager: Unified TaskLog management for CLI and API execution paths"""

import logging
import traceback
from datetime import datetime, timezone
from typing import Any, Callable, Mapping

from sqlalchemy import func, inspect, select

from fast_domain.invoke.duplicate_guard import (
    TaskAlreadyRunningError,
    TaskResourceBusyError,
    acquire_database_duplicate_guards,
    acquire_local_duplicate_guards,
)
from fast_domain.invoke.models import (
    CANCELLATION_OPTION_KEY,
    PID_CREATE_TIME_OPTION_KEY,
    RemoteResourceOwnership,
    TaskLog,
    TaskStatus,
    is_cancellation_marked,
)
from fast_domain.invoke.remote_resources import (
    REMOTE_FAIL_CLOSED,
    RemoteResourceOwnershipService,
)
from fast_domain.invoke.repository import TaskLogRepository
from fast_domain.invoke.result_sanitization import (
    DEFAULT_MAX_STORED_MESSAGE_CHARS,
    MESSAGE_TRUNCATED_MARKER,  # noqa: F401
    normalize_max_stored_message_chars,
    sanitize_task_message,
    sanitize_task_result,
    truncate_task_message,  # noqa: F401
)
from fast_domain.invoke.stale_detection import (
    ACTIVE_ARQ_JOB_STATUSES,
    STALE_ARQ_JOB_STATUSES,
    get_arq_job_statuses,
    mark_stale_arq_log,
    mark_stale_process_log,
    mark_stale_timeout_log,
)
from fast_domain.redaction import sanitize_traceback

try:
    import psutil
except ImportError:
    psutil = None

logger = logging.getLogger(__name__)

CANCEL_DELIVERY_LAG_OPTION_KEY = "cancel_delivery_lag"
_CANCEL_LAG_RATIO_THRESHOLD = 1.2
_CANCEL_LAG_SECONDS_THRESHOLD = 30.0
_CANCELLATION_ERROR_TYPES = frozenset(
    {"CancelledError", "TimeoutError", "TimeoutException"}
)

TERMINAL_STATUSES = frozenset(
    {
        TaskStatus.success.value,
        TaskStatus.error.value,
    }
)
def _coerce_positive_seconds(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None

    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None

    if seconds <= 0:
        return None
    return seconds


def _process_identity_matches_log(process: Any, log: TaskLog) -> bool:
    recorded_create_time = (log.option_json or {}).get(PID_CREATE_TIME_OPTION_KEY)
    return (
        recorded_create_time is None
        or process.create_time() == recorded_create_time
    )


def _round_seconds(value: float) -> float:
    return round(value, 3)


def _build_cancel_delivery_lag_payload(
    *,
    timeout_seconds: float,
    started_at: datetime,
    observed_at: datetime,
    exception: BaseException,
) -> dict[str, Any]:
    elapsed_seconds = max(
        0.0,
        (observed_at - started_at).total_seconds(),
    )
    late_seconds = elapsed_seconds - timeout_seconds
    threshold_seconds = max(
        timeout_seconds * (_CANCEL_LAG_RATIO_THRESHOLD - 1.0),
        _CANCEL_LAG_SECONDS_THRESHOLD,
    )
    warned = late_seconds > threshold_seconds

    return {
        "exception_type": type(exception).__name__,
        "timeout_seconds": _round_seconds(timeout_seconds),
        "elapsed_seconds": _round_seconds(elapsed_seconds),
        "late_seconds": _round_seconds(late_seconds),
        "threshold_seconds": _round_seconds(threshold_seconds),
        "warned": warned,
    }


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

    def __init__(self, settings: Mapping[str, Any]):
        """Initialize TaskLogManager with settings.

        Args:
            settings: Dictionary with keys:
                - enable_tracking: Enable task tracking (default: True)
                - enable_message_logging: Log message output (default: True)
                - max_stored_message_chars: Max TaskLog.message chars (default: 65536)
                - check_duplicate: Check for duplicate running tasks (default: True)
                - block_without_psutil: Block execution if psutil not available (default: True)
        """
        self.enable_tracking = settings.get("enable_tracking", True)
        self.enable_message_logging = settings.get("enable_message_logging", True)
        self.max_stored_message_chars = normalize_max_stored_message_chars(
            settings.get(
                "max_stored_message_chars",
                DEFAULT_MAX_STORED_MESSAGE_CHARS,
            )
        )
        self.check_duplicate = settings.get("check_duplicate", True)
        self.block_without_psutil = settings.get("block_without_psutil", True)

    def create(
        self,
        task_name: str,
        *,
        status: str = TaskStatus.running.value,
        resource_keys: tuple[str, ...] = (),
        resource_policy: str | None = None,
        option_json: Mapping[str, Any] | None = None,
    ) -> int:
        """Create TaskLog and return its ID.

        Args:
            task_name: Name of the task
            status: Initial status (default: running)

        Returns:
            int: ID of created TaskLog

        Raises:
            TaskAlreadyRunningError: If task is already running and check_duplicate=True
        """
        if resource_policy not in (None, REMOTE_FAIL_CLOSED):
            raise ValueError("unsupported resource policy")
        if resource_policy == REMOTE_FAIL_CLOSED and not resource_keys:
            raise ValueError("remote_fail_closed requires at least one resource key")
        now = datetime.now(timezone.utc)
        return self._create_once(
            task_name,
            status=status,
            now=now,
            resource_keys=resource_keys,
            resource_policy=resource_policy,
            option_json=option_json,
        )

    def _create_once(
        self,
        task_name: str,
        *,
        status: str,
        now: datetime,
        resource_keys: tuple[str, ...],
        resource_policy: str | None,
        option_json: Mapping[str, Any] | None,
    ) -> int:
        guard_keys = ([f"task:{task_name}"] if self.check_duplicate else []) + [
            f"resource:{resource_key}" for resource_key in resource_keys
        ]
        if guard_keys:
            # Keep process-local guards until the session context commits.
            with acquire_local_duplicate_guards(guard_keys):
                with self._get_db_session() as session:
                    acquire_database_duplicate_guards(session, guard_keys)
                    repo = TaskLogRepository(session=session)
                    if self.check_duplicate:
                        self._raise_if_duplicate_is_active(repo, task_name, now=now)
                    for resource_key in resource_keys:
                        self._raise_if_resource_is_active(
                            repo, resource_key, now=now, session=session
                        )
                    task_log_id = self._insert_task_log(
                        repo,
                        task_name,
                        status=status,
                        now=now,
                        resource_keys=resource_keys,
                        resource_policy=resource_policy,
                        option_json=option_json,
                    )
                    if resource_policy == REMOTE_FAIL_CLOSED:
                        claims = RemoteResourceOwnershipService(session)._acquire_locked(
                            resource_keys,
                            task_log_id=task_log_id,
                        )
                        log = session.get(TaskLog, task_log_id)
                        log.option_json = {
                            **(log.option_json or {}),
                            "resource_claims": [claim.resource_key for claim in claims],
                        }
                    return task_log_id

        with self._get_db_session() as session:
            repo = TaskLogRepository(session=session)
            task_log_id = self._insert_task_log(
                repo,
                task_name,
                status=status,
                now=now,
                resource_keys=resource_keys,
                resource_policy=resource_policy,
                option_json=option_json,
            )
            return task_log_id

    def _raise_if_resource_is_active(
        self,
        repo: TaskLogRepository,
        resource_key: str,
        *,
        now: datetime,
        session: Any,
    ) -> None:
        protected = self._get_remote_ownership(session, resource_key)
        if protected is not None:
            raise TaskResourceBusyError(
                f"Resource '{resource_key}' is {protected.status} by remote_fail_closed ownership"
            )
        for prev_log in repo.get_active_by_resource_key(resource_key):
            if (prev_log.option_json or {}).get("resource_policy") == REMOTE_FAIL_CLOSED:
                continue
            try:
                self._raise_if_log_is_active(prev_log, now=now)
            except TaskAlreadyRunningError as exc:
                raise TaskResourceBusyError(
                    f"Resource '{resource_key}' is already held by task "
                    f"'{prev_log.task_name}': {exc}"
                ) from exc

    @staticmethod
    def _get_remote_ownership(session: Any, resource_key: str):
        from fast_domain.invoke.models import RemoteResourceOwnership

        # The caller already holds a transaction advisory lock for this key.
        # This query intentionally does not reconcile host/PID data: those
        # fields are diagnostic only for remote_fail_closed ownership.
        if not inspect(session.get_bind()).has_table("remote_resource_ownerships"):
            return None
        return session.execute(
            select(RemoteResourceOwnership).where(
                RemoteResourceOwnership.resource_key == resource_key,
                RemoteResourceOwnership.status.in_(["held", "quarantined"]),
            )
        ).scalar_one_or_none()

    def _raise_if_duplicate_is_active(
        self,
        repo: TaskLogRepository,
        task_name: str,
        *,
        now: datetime,
    ) -> None:
        prev_log = repo.get_latest_by_task_name(task_name)

        if not prev_log:
            return
        if (prev_log.option_json or {}).get("resource_policy") == REMOTE_FAIL_CLOSED:
            from sqlalchemy.orm import object_session

            session = object_session(prev_log)
            if any(
                self._get_remote_ownership(session, key) is not None
                for key in (prev_log.resource_keys or [])
            ):
                raise TaskAlreadyRunningError(f"Task '{task_name}' has protected remote ownership")
            return
        self._raise_if_log_is_active(prev_log, now=now)

    def _raise_if_log_is_active(
        self,
        prev_log: TaskLog,
        *,
        now: datetime,
    ) -> None:
        task_name = prev_log.task_name
        if prev_log.status not in (
            TaskStatus.queued.value,
            TaskStatus.running.value,
        ):
            return

        if prev_log.arq_job_id:
            arq_status = get_arq_job_statuses([prev_log.arq_job_id])[prev_log.arq_job_id]
            if arq_status in ACTIVE_ARQ_JOB_STATUSES:
                raise TaskAlreadyRunningError(
                    f"Task '{task_name}' is already queued/running "
                    f"(arq_job_id: {prev_log.arq_job_id})"
                )
            if arq_status in STALE_ARQ_JOB_STATUSES:
                mark_stale_arq_log(
                    prev_log,
                    now=now,
                    arq_status=arq_status,
                )
                return
            # Unknown status, including a failed Redis lookup, is treated as active.
            raise TaskAlreadyRunningError(
                f"Task '{task_name}' is already queued/running "
                f"(arq_job_id: {prev_log.arq_job_id})"
            )

        # Use psutil only when the log is not associated with an arq job.
        if prev_log.pid and psutil is not None:
            try:
                process = psutil.Process(prev_log.pid)
                if not _process_identity_matches_log(process, prev_log):
                    mark_stale_process_log(prev_log, now=now)
                    return
                if process.is_running():
                    raise TaskAlreadyRunningError(
                        f"Task '{task_name}' is already running (PID: {prev_log.pid})"
                    )
            except (psutil.NoSuchProcess, ProcessLookupError):
                # Process doesn't exist, mark as error.
                mark_stale_process_log(prev_log, now=now)
            return

        if psutil is None:
            message = (
                f"psutil not installed. Cannot check if task '{task_name}' "
                "is really running because previous log is marked as running."
            )
            if self.block_without_psutil:
                raise TaskAlreadyRunningError(message)
            logger.warning(message + " Proceeding because block_without_psutil=False.")
            return

        raise TaskAlreadyRunningError(
            f"Task '{task_name}' is already queued/running, "
            "but the previous log has no pid or arq_job_id to verify."
        )

    @staticmethod
    def _insert_task_log(
        repo: TaskLogRepository,
        task_name: str,
        *,
        status: str,
        now: datetime,
        resource_keys: tuple[str, ...],
        resource_policy: str | None,
        option_json: Mapping[str, Any] | None,
    ) -> int:
        started_at = now if status == TaskStatus.running.value else None
        task_log = repo.create_task_log(
            task_name,
            status=status,
            resource_keys=list(resource_keys),
            option_json=(dict(option_json) if option_json is not None else None),
        )
        task_log.started_at = started_at
        if resource_policy is not None:
            task_log.option_json = {
                **(task_log.option_json or {}),
                "resource_policy": resource_policy,
                "execution_claimed": status == TaskStatus.running.value,
            }
        return task_log.id

    def update_success(
        self,
        task_log_id: int,
        message: str,
        result: Any = None,
    ) -> None:
        """Update TaskLog on successful execution.

        Args:
            task_log_id: ID of the TaskLog
            message: Output message from task execution
            result: Optional structured task return value to persist
        """
        message_content = (
            sanitize_task_message(message, self.max_stored_message_chars)
            if self.enable_message_logging and message
            else None
        )
        result_content = sanitize_task_result(
            result,
            self.max_stored_message_chars,
        )

        if message_content is None and result_content is None:
            return

        with self._get_db_session() as session:
            repo = TaskLogRepository(session=session)
            log = repo.get_by_id(task_log_id)
            if log:
                if log.status in TERMINAL_STATUSES:
                    return
                if message_content is not None:
                    log.message = message_content
                if result_content is not None:
                    option_json = dict(log.option_json or {})
                    option_json["result"] = result_content
                    log.option_json = option_json

    def mark_running(self, task_log_id: int) -> bool:
        """Transition TaskLog from queued to running.

        Args:
            task_log_id: ID of the TaskLog
        """
        now = datetime.now(timezone.utc)
        with self._get_db_session() as session:
            log = session.execute(
                select(TaskLog)
                .where(TaskLog.id == task_log_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            ).scalar_one_or_none()
            if log is None or log.status in TERMINAL_STATUSES:
                return False
            persisted_policy = (log.option_json or {}).get("resource_policy")
            if persisted_policy == REMOTE_FAIL_CLOSED:
                if not inspect(session.get_bind()).has_table("remote_resource_ownerships"):
                    return False
                ownerships = session.execute(
                    select(RemoteResourceOwnership)
                    .where(RemoteResourceOwnership.task_log_id == task_log_id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                ).scalars().all()
                expected_claims = (log.option_json or {}).get("resource_claims")
                if isinstance(expected_claims, dict):
                    expected_keys = set(expected_claims)
                    expected_tokens = expected_claims
                elif isinstance(expected_claims, list):
                    expected_keys = set(expected_claims)
                    expected_tokens = None
                else:
                    expected_keys = set()
                    expected_tokens = None
                ownership_keys = {row.resource_key for row in ownerships}
                if (
                    not expected_keys
                    or expected_keys != set(log.resource_keys or [])
                    or ownership_keys != expected_keys
                    or (
                        expected_tokens is not None
                        and {row.resource_key: row.token for row in ownerships}
                        != expected_tokens
                    )
                    or any(
                        ownership.policy != REMOTE_FAIL_CLOSED or ownership.status != "held"
                        for ownership in ownerships
                    )
                ):
                    return False
                option_json = dict(log.option_json or {})
                if option_json.get("execution_claimed") is True:
                    return False
                option_json["execution_claimed"] = True
                log.option_json = option_json
            log.status = TaskStatus.running.value
            log.started_at = now
            return True

    def set_arq_job_id(self, task_log_id: int, arq_job_id: str | None) -> None:
        """Store the arq job id for a queued TaskLog."""
        if not arq_job_id:
            return

        with self._get_db_session() as session:
            repo = TaskLogRepository(session=session)
            log = repo.get_by_id(task_log_id)
            if log:
                log.arq_job_id = arq_job_id

    def record_output_truncation(
        self,
        task_log_id: int,
        *,
        stdout_truncated: bool,
        stderr_truncated: bool,
    ) -> None:
        """Store deterministic metadata when captured task output was truncated."""
        if not stdout_truncated and not stderr_truncated:
            return

        with self._get_db_session() as session:
            repo = TaskLogRepository(session=session)
            log = repo.get_by_id(task_log_id)
            if log and log.status not in TERMINAL_STATUSES:
                option_json = dict(log.option_json or {})
                option_json["output_truncation"] = {
                    "max_chars_per_stream": self.max_stored_message_chars,
                    "stdout": stdout_truncated,
                    "stderr": stderr_truncated,
                }
                log.option_json = option_json

    def record_timeout(self, task_log_id: int, timeout_seconds: Any) -> None:
        """Store deterministic metadata for a hard execution timeout."""
        timeout = _coerce_positive_seconds(timeout_seconds)
        if timeout is None:
            return

        with self._get_db_session() as session:
            repo = TaskLogRepository(session=session)
            log = repo.get_by_id(task_log_id)
            if log and (
                log.status not in TERMINAL_STATUSES
                or (
                    log.status == TaskStatus.error.value
                    and log.error_type in _CANCELLATION_ERROR_TYPES
                    and is_cancellation_marked(log.option_json)
                )
            ):
                option_json = dict(log.option_json or {})
                option_json["timeout"] = {
                    "timed_out": True,
                    "timeout_seconds": timeout,
                }
                log.option_json = option_json

    def record_cancellation(
        self,
        task_log_id: int,
        *,
        timed_out: bool,
        orphaned_descendant: bool = False,
    ) -> None:
        """Store a marker distinguishing a worker-cancelled task from a genuine
        failure. Written unconditionally, unlike record_timeout /
        record_cancel_delivery_lag which require a declared timeout."""
        with self._get_db_session() as session:
            repo = TaskLogRepository(session=session)
            log = repo.get_by_id(task_log_id)
            if log and (
                log.status not in TERMINAL_STATUSES
                or (
                    log.status == TaskStatus.error.value
                    and log.error_type in _CANCELLATION_ERROR_TYPES
                )
            ):
                option_json = dict(log.option_json or {})
                option_json[CANCELLATION_OPTION_KEY] = {
                    "cancelled": True,
                    "timed_out": timed_out,
                }
                if orphaned_descendant:
                    option_json[CANCELLATION_OPTION_KEY]["orphaned_descendant"] = True
                log.option_json = option_json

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
        tb_message = sanitize_traceback(traceback.format_exc())
        message_content = (
            sanitize_task_message(message, self.max_stored_message_chars)
            if self.enable_message_logging
            else ""
        )

        with self._get_db_session() as session:
            repo = TaskLogRepository(session=session)
            log = repo.get_by_id(task_log_id)
            if log:
                if log.status in TERMINAL_STATUSES:
                    return
                log.error_type = error_type
                log.message = message_content
                option_json = dict(log.option_json or {})
                option_json["traceback"] = tb_message
                log.option_json = option_json

        logger.error(f"Task failed: {error_type}")

    def record_cancel_delivery_lag(
        self,
        task_log_id: int,
        exception: BaseException,
        timeout_seconds: Any,
        *,
        observed_at: datetime | None = None,
    ) -> None:
        """Persist and warn about cancellation delivery that arrived far late."""
        timeout = _coerce_positive_seconds(timeout_seconds)
        if timeout is None:
            return

        now = observed_at or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        warning_payload: dict[str, Any] | None = None
        task_name = ""

        with self._get_db_session() as session:
            repo = TaskLogRepository(session=session)
            log = repo.get_by_id(task_log_id)
            if not log or log.status in TERMINAL_STATUSES or log.started_at is None:
                return

            task_name = log.task_name
            payload = _build_cancel_delivery_lag_payload(
                timeout_seconds=timeout,
                started_at=log.started_at,
                observed_at=now,
                exception=exception,
            )
            option_json = dict(log.option_json or {})
            option_json[CANCEL_DELIVERY_LAG_OPTION_KEY] = payload
            log.option_json = option_json
            if payload["warned"]:
                warning_payload = payload

        if warning_payload is not None:
            logger.warning(
                "job %s cancelled %.0fs late (timeout=%.0fs, elapsed=%.0fs); "
                "worker event loop may be starved (host overload / blocking code)",
                task_name,
                warning_payload["late_seconds"],
                warning_payload["timeout_seconds"],
                warning_payload["elapsed_seconds"],
            )

    def finalize(
        self,
        task_log_id: int,
        *,
        status: str | None = None,
        remote_acknowledged_completion: bool = False,
    ) -> None:
        """Mark task as completed with final status.

        If status is not provided, determines final status from error_type:
        - error_type is set → error
        - otherwise → success

        Args:
            task_log_id: ID of the TaskLog
            status: Explicit final status (optional)
        """
        now = datetime.now(timezone.utc)
        with self._get_db_session() as session:
            log = session.execute(
                select(TaskLog).where(TaskLog.id == task_log_id)
                .with_for_update().execution_options(populate_existing=True)
            ).scalar_one_or_none()
            if log:
                if log.status in TERMINAL_STATUSES:
                    return
                if status:
                    log.status = status
                else:
                    log.status = (
                        TaskStatus.error.value
                        if log.error_type
                        else TaskStatus.success.value
                    )
                log.finished_at = now
                self._finalize_remote_resource_ownership(
                    session,
                    log,
                    remote_acknowledged_completion=remote_acknowledged_completion,
                )

    @staticmethod
    def _finalize_remote_resource_ownership(
        session: Any,
        log: TaskLog,
        *,
        remote_acknowledged_completion: bool = False,
    ) -> None:
        if not inspect(session.get_bind()).has_table("remote_resource_ownerships"):
            return

        option_json = log.option_json or {}
        ownership_service = RemoteResourceOwnershipService(session)
        should_release = (
            option_json.get("execution_claimed") is False
            or (
                remote_acknowledged_completion is True
                and log.status == TaskStatus.success.value
            )
        )
        if should_release:
            for claim in ownership_service.get_claims_for_task_log(log.id):
                ownership_service.release(claim)
            ownership_service.quarantine_task_log(
                log.id,
                "task terminal state left remote ownership unreleased",
            )
            return

        ownership_service.quarantine_task_log(
            log.id,
            "task terminal state lacks explicit remote cleanup acknowledgement",
        )

    @staticmethod
    def _mark_stale_remote_fail_closed_log(
        session: Any,
        task_log_id: int,
        observed_status: str,
        stale_marker: Callable[[TaskLog], None],
    ) -> None:
        log = session.execute(
            select(TaskLog)
            .where(TaskLog.id == task_log_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if (
            log is None
            or log.status in TERMINAL_STATUSES
            or log.status != observed_status
            or (log.option_json or {}).get("resource_policy") != REMOTE_FAIL_CLOSED
        ):
            return

        stale_marker(log)
        TaskLogManager._finalize_remote_resource_ownership(session, log)

    @staticmethod
    def _mark_stale_log(
        session: Any,
        log: TaskLog,
        stale_marker: Callable[[TaskLog], None],
    ) -> None:
        if (log.option_json or {}).get("resource_policy") == REMOTE_FAIL_CLOSED:
            TaskLogManager._mark_stale_remote_fail_closed_log(
                session,
                log.id,
                log.status,
                stale_marker,
            )
            return

        stale_marker(log)

    @staticmethod
    def get_running_task_names(
        *,
        task_timeouts: Mapping[str, Any] | None = None,
        stale_timeout_grace_seconds: Any = 0,
    ) -> set:
        """Return a set of task names whose processes are verified to be still running.

        For performance, this checks only the latest running log per task name,
        then validates the process via psutil and clears stale flags automatically.

        ``task_timeouts`` maps task names to per-path declared ARQ timeouts.
        API job timeouts apply to logs with an ARQ job ID, while cron timeouts
        apply to logs marked as ARQ cron executions. A running log older than
        its applicable timeout plus the configured grace period is finalized
        before ARQ or process reconciliation.

        Returns:
            set: Set of task names confirmed as still running
        """
        active_statuses = (TaskStatus.queued.value, TaskStatus.running.value)
        resolved_task_timeouts = task_timeouts or {}
        grace_seconds = _coerce_positive_seconds(stale_timeout_grace_seconds) or 0.0
        try:
            with TaskLogManager._get_db_session() as session:
                latest_active_ids = (
                    select(func.max(TaskLog.id).label("id"))
                    .where(TaskLog.status.in_(active_statuses))
                    .group_by(TaskLog.task_name)
                )

                logs = (
                    session.query(TaskLog)
                    .filter(TaskLog.id.in_(latest_active_ids))
                    .all()
                )

                running_names = set()
                now = datetime.now(timezone.utc)
                arq_statuses = get_arq_job_statuses(
                    log.arq_job_id for log in logs if log.arq_job_id
                )
                for log in logs:
                    timeout_by_origin = resolved_task_timeouts.get(log.task_name)
                    if isinstance(timeout_by_origin, Mapping):
                        if log.arq_job_id:
                            timeout_value = timeout_by_origin.get("arq_job")
                        elif (
                            (log.option_json or {}).get("execution_origin")
                            == "arq_cron"
                        ):
                            timeout_value = timeout_by_origin.get("arq_cron")
                        else:
                            timeout_value = None
                    elif log.arq_job_id:
                        timeout_value = timeout_by_origin
                    else:
                        timeout_value = None
                    timeout_seconds = _coerce_positive_seconds(
                        timeout_value
                    )
                    if (
                        timeout_seconds is not None
                        and log.status == TaskStatus.running.value
                        and log.started_at is not None
                        and (
                            now - log.started_at
                        ).total_seconds()
                        > timeout_seconds + grace_seconds
                    ):
                        TaskLogManager._mark_stale_log(
                            session,
                            log,
                            lambda stale_log: mark_stale_timeout_log(
                                stale_log,
                                now=now,
                                timeout_seconds=timeout_seconds,
                                grace_seconds=grace_seconds,
                            ),
                        )
                        continue

                    if log.arq_job_id:
                        arq_status = arq_statuses[log.arq_job_id]
                        if arq_status in ACTIVE_ARQ_JOB_STATUSES:
                            running_names.add(log.task_name)
                        elif arq_status in STALE_ARQ_JOB_STATUSES:
                            TaskLogManager._mark_stale_log(
                                session,
                                log,
                                lambda stale_log: mark_stale_arq_log(
                                    stale_log,
                                    now=now,
                                    arq_status=arq_status,
                                ),
                            )
                        else:
                            # Unknown status or reconciliation failure: keep the
                            # conservative existing behavior and trust the DB.
                            running_names.add(log.task_name)
                        continue

                    if psutil is not None and log.pid:
                        try:
                            process = psutil.Process(log.pid)
                            if not _process_identity_matches_log(process, log):
                                TaskLogManager._mark_stale_log(
                                    session,
                                    log,
                                    lambda stale_log: mark_stale_process_log(
                                        stale_log,
                                        now=now,
                                    ),
                                )
                                continue
                            if process.is_running():
                                running_names.add(log.task_name)
                            else:
                                TaskLogManager._mark_stale_log(
                                    session,
                                    log,
                                    lambda stale_log: mark_stale_process_log(
                                        stale_log,
                                        now=now,
                                    ),
                                )
                        except (psutil.NoSuchProcess, ProcessLookupError):
                            TaskLogManager._mark_stale_log(
                                session,
                                log,
                                lambda stale_log: mark_stale_process_log(
                                    stale_log,
                                    now=now,
                                ),
                            )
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
