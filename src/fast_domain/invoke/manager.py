"""TaskLogManager: Unified TaskLog management for CLI and API execution paths"""

import json
import logging
import re
import threading
import traceback
from collections.abc import Mapping as MappingABC
from datetime import datetime, timezone
from typing import Any, Mapping, Optional

from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError

from fast_domain.invoke.models import TaskLog, TaskStatus
from fast_domain.invoke.repository import TaskLogRepository

try:
    import psutil
except ImportError:
    psutil = None

logger = logging.getLogger(__name__)

MAX_STORED_TRACEBACK_CHARS = 8192
DEFAULT_MAX_STORED_MESSAGE_CHARS = 65536
MESSAGE_TRUNCATED_MARKER = "\n...[message truncated]...\n"
CANCEL_DELIVERY_LAG_OPTION_KEY = "cancel_delivery_lag"
_CANCEL_LAG_RATIO_THRESHOLD = 1.2
_CANCEL_LAG_SECONDS_THRESHOLD = 30.0
_JSON_SEPARATORS = (",", ":")
_SENSITIVE_TEXT_PATTERNS = (
    re.compile(
        r"(?i)(authorization\s*[:=]\s*)(bearer\s+)?([^\s,;]+)",
    ),
    re.compile(
        r"(?i)((?:password|passwd|pwd|token|secret|api[_-]?key)\s*[:=]\s*)(['\"]?)([^'\"\s,;}]+)(['\"]?)",
    ),
)

TERMINAL_STATUSES = frozenset(
    {
        TaskStatus.success.value,
        TaskStatus.error.value,
    }
)
ACTIVE_ARQ_JOB_STATUSES = frozenset({"deferred", "queued", "in_progress"})
STALE_ARQ_JOB_STATUSES = frozenset({"complete", "not_found"})
_DUPLICATE_GUARD_LOCK = threading.Lock()
_DUPLICATE_GUARD_LOCKS: dict[str, threading.Lock] = {}


class TaskAlreadyRunningError(Exception):
    """Task is already running"""

    pass


class TaskResourceBusyError(TaskAlreadyRunningError):
    """A declared task resource is already held by another active task."""


def redact_sensitive_text(text: str) -> str:
    """Redact common credential patterns from task output text."""
    redacted = text
    for pattern in _SENSITIVE_TEXT_PATTERNS:
        if pattern.groups >= 4:
            redacted = pattern.sub(r"\1\2[REDACTED]\4", redacted)
        else:
            redacted = pattern.sub(r"\1\2[REDACTED]", redacted)
    return redacted


def _truncate_traceback(traceback_text: str) -> str:
    if len(traceback_text) <= MAX_STORED_TRACEBACK_CHARS:
        return traceback_text
    suffix = "\n...[traceback truncated]"
    return traceback_text[: MAX_STORED_TRACEBACK_CHARS - len(suffix)] + suffix


def _sanitize_traceback(traceback_text: str) -> str:
    return _truncate_traceback(redact_sensitive_text(traceback_text))


def truncate_task_message(
    message: str,
    max_chars: int = DEFAULT_MAX_STORED_MESSAGE_CHARS,
) -> str:
    """Limit task output while preserving both the beginning and the end."""
    if max_chars <= 0:
        return ""
    if len(message) <= max_chars:
        return message

    marker = MESSAGE_TRUNCATED_MARKER
    if max_chars <= len(marker):
        return marker[:max_chars]

    available_chars = max_chars - len(marker)
    head_chars = (available_chars + 1) // 2
    tail_chars = available_chars // 2
    tail = message[-tail_chars:] if tail_chars else ""
    return message[:head_chars] + marker + tail


def sanitize_task_message(
    message: str,
    max_chars: int = DEFAULT_MAX_STORED_MESSAGE_CHARS,
) -> str:
    """Redact credentials and cap task output text."""
    return truncate_task_message(redact_sensitive_text(message), max_chars)


def _sanitize_json_strings(value: Any) -> Any:
    if isinstance(value, str):
        return redact_sensitive_text(value)
    if isinstance(value, list):
        return [_sanitize_json_strings(item) for item in value]
    if isinstance(value, tuple):
        return [_sanitize_json_strings(item) for item in value]
    if isinstance(value, MappingABC):
        return {key: _sanitize_json_strings(item) for key, item in value.items()}
    return value


def _compact_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=_JSON_SEPARATORS)


def _coerce_task_result_mapping(result: Any) -> dict[str, Any] | None:
    if isinstance(result, MappingABC):
        return dict(result)

    to_dict = getattr(result, "to_dict", None)
    if to_dict is None or not callable(to_dict):
        return None

    try:
        mapped = to_dict()
    except Exception as exc:
        logger.warning("Failed to serialize task result via to_dict(): %s", exc)
        return None

    if not isinstance(mapped, MappingABC):
        return None
    return dict(mapped)


def _truncate_result_json(result_json: str, max_chars: int) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "_truncated": True,
        "json": truncate_task_message(result_json, max_chars),
    }
    while len(_compact_json(payload)) > max_chars and payload["json"]:
        overflow = len(_compact_json(payload)) - max_chars
        payload["json"] = payload["json"][: max(0, len(payload["json"]) - overflow - 1)]
    return payload


def sanitize_task_result(
    result: Any,
    max_chars: int = DEFAULT_MAX_STORED_MESSAGE_CHARS,
) -> dict[str, Any] | None:
    """Return a JSON-safe task result mapping for TaskLog.option_json."""
    mapped = _coerce_task_result_mapping(result)
    if mapped is None:
        return None

    sanitized = _sanitize_json_strings(mapped)
    try:
        result_json = _compact_json(sanitized)
    except (TypeError, ValueError):
        return None

    if max_chars <= 0:
        return {"_truncated": True, "json": ""}
    if len(result_json) <= max_chars:
        return sanitized
    return _truncate_result_json(result_json, max_chars)


def normalize_max_stored_message_chars(value: Any) -> int:
    """Return a usable stored-message cap, falling back on invalid config."""
    if isinstance(value, bool):
        return DEFAULT_MAX_STORED_MESSAGE_CHARS

    try:
        return int(value)
    except (TypeError, ValueError):
        return DEFAULT_MAX_STORED_MESSAGE_CHARS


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


def _ensure_aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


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
        (_ensure_aware_utc(observed_at) - _ensure_aware_utc(started_at)).total_seconds(),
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


def _get_arq_job_status(arq_job_id: str) -> str | None:
    """Return the current arq job status, or None when it cannot be checked."""
    try:
        from arq.jobs import (
            default_queue_name,
            in_progress_key_prefix,
            result_key_prefix,
            timestamp_ms,
        )
        from redis import Redis
        from repom.config import config as repom_config

        redis = Redis(
            host=repom_config.redis.host,
            port=repom_config.redis.port,
            db=repom_config.redis.database,
            password=repom_config.redis.password or None,
        )
        try:
            with redis.pipeline(transaction=True) as pipeline:
                pipeline.exists(result_key_prefix + arq_job_id)
                pipeline.exists(in_progress_key_prefix + arq_job_id)
                pipeline.zscore(default_queue_name, arq_job_id)
                is_complete, is_in_progress, score = pipeline.execute()
        finally:
            redis.close()

        if is_complete:
            return "complete"
        if is_in_progress:
            return "in_progress"
        if score:
            return "deferred" if score > timestamp_ms() else "queued"
        return "not_found"
    except Exception as exc:
        logger.warning(
            "Failed to reconcile arq job %s; trusting TaskLog state: %s",
            arq_job_id,
            exc,
        )
        return None


def _mark_stale_arq_log(log: TaskLog, *, now: datetime, arq_status: str) -> None:
    log.status = TaskStatus.error.value
    log.finished_at = now
    log.error_type = "StaleArqJob"
    log.message = (
        f"Arq job '{log.arq_job_id}' is no longer active "
        f"(status: {arq_status}); finalized stale TaskLog."
    )


def _mark_stale_process_log(log: TaskLog, *, now: datetime) -> None:
    log.status = TaskStatus.error.value
    log.finished_at = now
    log.error_type = "StaleTaskProcess"
    log.message = (
        f"Task '{log.task_name}' process with PID {log.pid} is no longer running; "
        "finalized stale TaskLog."
    )


def _get_duplicate_guard_lock(task_name: str) -> threading.Lock:
    with _DUPLICATE_GUARD_LOCK:
        lock = _DUPLICATE_GUARD_LOCKS.get(task_name)
        if lock is None:
            lock = threading.Lock()
            _DUPLICATE_GUARD_LOCKS[task_name] = lock
        return lock


def _advisory_lock_key(task_name: str) -> int:
    import hashlib

    digest = hashlib.blake2b(
        task_name.encode("utf-8"),
        digest_size=8,
        person=b"fastdom",
    ).digest()
    return int.from_bytes(digest, byteorder="big", signed=True)


def _acquire_database_duplicate_guard(session: Any, task_name: str) -> None:
    bind = session.get_bind()
    if bind.dialect.name != "postgresql":
        return

    session.execute(
        text("SELECT pg_advisory_xact_lock(:lock_key)"),
        {"lock_key": _advisory_lock_key(task_name)},
    )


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
        now = datetime.now(timezone.utc)
        try:
            return self._create_once(
                task_name,
                status=status,
                now=now,
                resource_keys=resource_keys,
            )

        except OperationalError:
            # Table doesn't exist, create it
            with self._get_db_session() as session:
                TaskLog.__table__.create(bind=session.bind, checkfirst=True)

            # Retry
            return self._create_once(
                task_name,
                status=status,
                now=now,
                resource_keys=resource_keys,
            )

    def _create_once(
        self,
        task_name: str,
        *,
        status: str,
        now: datetime,
        resource_keys: tuple[str, ...],
    ) -> int:
        guard_keys = ([f"task:{task_name}"] if self.check_duplicate else []) + [
            f"resource:{resource_key}" for resource_key in resource_keys
        ]
        if guard_keys:
            guard_keys = sorted(set(guard_keys))
            locks = [_get_duplicate_guard_lock(key) for key in guard_keys]
            for lock in locks:
                lock.acquire()
            try:
                with self._get_db_session() as session:
                    for key in guard_keys:
                        _acquire_database_duplicate_guard(session, key)
                    repo = TaskLogRepository(session=session)
                    if self.check_duplicate:
                        self._raise_if_duplicate_is_active(repo, task_name, now=now)
                    for resource_key in resource_keys:
                        self._raise_if_resource_is_active(repo, resource_key, now=now)
                    return self._insert_task_log(
                        repo,
                        task_name,
                        status=status,
                        now=now,
                        resource_keys=resource_keys,
                    )
            finally:
                for lock in reversed(locks):
                    lock.release()

        with self._get_db_session() as session:
            repo = TaskLogRepository(session=session)
            return self._insert_task_log(
                repo,
                task_name,
                status=status,
                now=now,
                resource_keys=resource_keys,
            )

    def _raise_if_resource_is_active(
        self,
        repo: TaskLogRepository,
        resource_key: str,
        *,
        now: datetime,
    ) -> None:
        for prev_log in repo.get_active_by_resource_key(resource_key):
            try:
                self._raise_if_log_is_active(prev_log, now=now)
            except TaskAlreadyRunningError as exc:
                raise TaskResourceBusyError(
                    f"Resource '{resource_key}' is already held by task "
                    f"'{prev_log.task_name}': {exc}"
                ) from exc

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

        # Use psutil to verify process is really running.
        if prev_log.pid and psutil is not None:
            try:
                process = psutil.Process(prev_log.pid)
                if process.is_running():
                    raise TaskAlreadyRunningError(
                        f"Task '{task_name}' is already running (PID: {prev_log.pid})"
                    )
            except (psutil.NoSuchProcess, ProcessLookupError):
                # Process doesn't exist, mark as error.
                _mark_stale_process_log(prev_log, now=now)
            return

        if prev_log.arq_job_id:
            arq_status = _get_arq_job_status(prev_log.arq_job_id)
            if arq_status in ACTIVE_ARQ_JOB_STATUSES:
                raise TaskAlreadyRunningError(
                    f"Task '{task_name}' is already queued/running "
                    f"(arq_job_id: {prev_log.arq_job_id})"
                )
            if arq_status in STALE_ARQ_JOB_STATUSES:
                _mark_stale_arq_log(
                    prev_log,
                    now=now,
                    arq_status=arq_status,
                )
                return
            raise TaskAlreadyRunningError(
                f"Task '{task_name}' is already queued/running "
                f"(arq_job_id: {prev_log.arq_job_id})"
            )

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
    ) -> int:
        started_at = now if status == TaskStatus.running.value else None
        task_log = repo.create_task_log(
            task_name,
            status=status,
            resource_keys=list(resource_keys),
        )
        task_log.started_at = started_at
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

    def mark_running(self, task_log_id: int) -> None:
        """Transition TaskLog from queued to running.

        Args:
            task_log_id: ID of the TaskLog
        """
        now = datetime.now(timezone.utc)
        with self._get_db_session() as session:
            repo = TaskLogRepository(session=session)
            log = repo.get_by_id(task_log_id)
            if log:
                if log.status in TERMINAL_STATUSES:
                    return
                log.status = TaskStatus.running.value
                log.started_at = now

    def set_arq_job_id(self, task_log_id: int, arq_job_id: str | None) -> None:
        """Store the arq job id for a queued TaskLog."""
        if not arq_job_id:
            return

        with self._get_db_session() as session:
            repo = TaskLogRepository(session=session)
            log = repo.get_by_id(task_log_id)
            if log:
                log.arq_job_id = arq_job_id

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
        tb_message = _sanitize_traceback(traceback.format_exc())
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
                option_json = log.option_json or {}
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

    def finalize(self, task_log_id: int, *, status: str | None = None) -> None:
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
            repo = TaskLogRepository(session=session)
            log = repo.get_by_id(task_log_id)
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

    @staticmethod
    def get_running_task_names() -> set:
        """Return a set of task names whose processes are verified to be still running.

        For performance, this checks only the latest running log per task name,
        then validates the process via psutil and clears stale flags automatically.

        Returns:
            set: Set of task names confirmed as still running
        """
        active_statuses = (TaskStatus.queued.value, TaskStatus.running.value)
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
                for log in logs:
                    if log.arq_job_id:
                        arq_status = _get_arq_job_status(log.arq_job_id)
                        if arq_status in ACTIVE_ARQ_JOB_STATUSES:
                            running_names.add(log.task_name)
                        elif arq_status in STALE_ARQ_JOB_STATUSES:
                            _mark_stale_arq_log(
                                log,
                                now=now,
                                arq_status=arq_status,
                            )
                        else:
                            # Unknown status or reconciliation failure: keep the
                            # conservative existing behavior and trust the DB.
                            running_names.add(log.task_name)
                        continue

                    if psutil is not None and log.pid:
                        try:
                            process = psutil.Process(log.pid)
                            if process.is_running():
                                running_names.add(log.task_name)
                            else:
                                _mark_stale_process_log(log, now=now)
                        except (psutil.NoSuchProcess, ProcessLookupError):
                            _mark_stale_process_log(log, now=now)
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
