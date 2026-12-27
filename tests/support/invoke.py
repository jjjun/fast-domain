from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

from repom.database import get_reusable_sync_transaction

from fast_domain.errorlog.models import ErrorLog
from fast_domain.invoke.manager import DEFAULT_MAX_STORED_MESSAGE_CHARS, TaskLogManager
from fast_domain.invoke.models import TaskLog, TaskStatus


def get_latest_task_log() -> dict[str, object]:
    with get_reusable_sync_transaction() as session:
        log = session.query(TaskLog).order_by(TaskLog.id.desc()).first()
        if log is None:
            return {}

        return {
            "task_name": log.task_name,
            "error_type": log.error_type,
            "message": log.message,
            "status": log.status,
            "pid": log.pid,
            "option_json": log.option_json,
        }


def get_task_logs_count() -> int:
    with get_reusable_sync_transaction() as session:
        return session.query(TaskLog).count()


def insert_task_log(
    *, task_name: str, created_at: datetime, status: str
) -> int:
    with get_reusable_sync_transaction() as session:
        log = TaskLog(
            task_name=task_name,
            status=status,
            error_type="",
            message="seed",
            pid=1000,
            created_at=created_at,
        )
        session.add(log)
        session.flush()
        return int(log.id)


def add_task_log(
    session,
    task_name: str,
    *,
    status: str,
    started_at: datetime,
    duration_sec: float | None,
    error_type: str = "",
    result: dict | None = None,
    cancellation: dict | None = None,
    message: str = "",
) -> TaskLog:
    option_json: dict = {}
    if result is not None:
        option_json["result"] = result
    if cancellation is not None:
        option_json["cancellation"] = cancellation
    log = TaskLog(
        task_name=task_name,
        status=status,
        error_type=error_type,
        message=message,
        pid=1000,
        started_at=started_at,
        finished_at=(
            started_at + timedelta(seconds=duration_sec)
            if duration_sec is not None
            else None
        ),
        created_at=started_at,
        option_json=option_json or None,
    )
    session.add(log)
    session.flush()
    return log


def make_error_log(
    *,
    message: str = "boom",
    path: str = "/api/issues/1/issues",
    route: str = "/api/issues/{project}/issues",
    traceback: str | None = None,
    error_type: str = "ValueError",
    status_code: int = 500,
) -> ErrorLog:
    return ErrorLog(
        source="request",
        kind="ERROR",
        method="GET",
        path=path,
        status_code=status_code,
        error_type=error_type,
        message=message,
        traceback=traceback
        or 'Traceback (most recent call last):\n  File "app.py", line 4, in run\nValueError: failed',
        request_id="request-id",
        logger_name="fast_domain.errorlog",
        context_json={"route": route, "nested": {"message": message}},
        occurred_at=datetime.now(timezone.utc),
    )


def seed_error_log(
    *,
    message: str = "boom",
    path: str = "/api/issues/1/issues",
    route: str = "/api/issues/{project}/issues",
    traceback: str | None = None,
    error_type: str = "ValueError",
    status_code: int = 500,
) -> int:
    item = make_error_log(
        message=message,
        path=path,
        route=route,
        traceback=traceback,
        error_type=error_type,
        status_code=status_code,
    )
    with get_reusable_sync_transaction() as session:
        session.add(item)
        session.flush()
        return int(item.id)


def make_tracking_settings(**overrides: Any) -> dict[str, Any]:
    settings = {
        "enable_tracking": True,
        "enable_message_logging": True,
        "check_duplicate": False,
        "block_without_psutil": True,
    }
    settings.update(overrides)
    return settings


def make_manager(**overrides: Any) -> TaskLogManager:
    return TaskLogManager(make_tracking_settings(**overrides))


def make_executor_config(
    *,
    enable_tracking: bool = True,
    enable_message_logging: bool = False,
    max_stored_message_chars: int = DEFAULT_MAX_STORED_MESSAGE_CHARS,
    check_duplicate: bool = False,
    block_without_psutil: bool = True,
    errorlog_enable: bool = False,
    errorlog: Any | None = None,
) -> Mock:
    config = Mock()
    config.errorlog = errorlog or SimpleNamespace(enable=errorlog_enable)
    config.tasks = Mock()
    config.tasks.enable_tracking = enable_tracking
    config.tasks.enable_message_logging = enable_message_logging
    config.tasks.max_stored_message_chars = max_stored_message_chars
    config.tasks.check_duplicate = check_duplicate
    config.tasks.block_without_psutil = block_without_psutil

    return config


def seed_sample_task_logs(session) -> list[TaskLog]:
    logs = [
        TaskLog(
            task_name="task_a",
            status=TaskStatus.success.value,
            error_type="",
            message="task_a completed",
            pid=1000,
        ),
        TaskLog(
            task_name="task_a",
            status=TaskStatus.error.value,
            error_type="ValueError",
            message="task_a failed",
            pid=1001,
        ),
        TaskLog(
            task_name="task_b",
            status=TaskStatus.running.value,
            error_type="",
            message="task_b in progress",
            pid=os.getpid(),
        ),
        TaskLog(
            task_name="task_c",
            status=TaskStatus.error.value,
            error_type="RuntimeError",
            message="task_c crashed",
            pid=1003,
        ),
    ]
    session.add_all(logs)
    session.flush()
    return logs


def seed_pattern_task_logs(session) -> list[str]:
    names = [
        "zoo-media.collect",
        "prefix-zoo-media.collect",
        "zoo-media.transcript",
        "zoo-media",
        "other.task",
    ]
    session.add_all(
        [
            TaskLog(
                task_name=name,
                status=TaskStatus.success.value,
                error_type="",
                message=f"{name} completed",
                pid=1000,
            )
            for name in names
        ]
    )
    session.flush()
    return names


def make_fake_task_log_manager() -> tuple[type[Any], list[tuple]]:
    calls: list[tuple] = []

    class FakeTaskLogManager:
        def __init__(self, settings):
            pass

        def update_error(self, task_log_id, exception, message):
            calls.append((task_log_id, type(exception).__name__, message))

        def record_cancellation(
            self, task_log_id, *, timed_out, orphaned_descendant=False
        ):
            calls.append(
                ("cancellation", task_log_id, timed_out, True)
                if orphaned_descendant
                else ("cancellation", task_log_id, timed_out)
            )

        def record_timeout(self, task_log_id, timeout_seconds):
            calls.append(("timeout", task_log_id, timeout_seconds))

        def record_cancel_delivery_lag(self, task_log_id, exception, timeout_seconds):
            calls.append(
                ("lag", task_log_id, type(exception).__name__, timeout_seconds)
            )

        def finalize(self, task_log_id):
            calls.append(("finalize", task_log_id))

    return FakeTaskLogManager, calls
