"""Unit tests for stale-state finalization error-type constants."""

from __future__ import annotations

from datetime import datetime, timezone

from fast_domain.invoke.models import TaskLog
from fast_domain.invoke.stale_detection import (
    STALE_ARQ_JOB_ERROR_TYPE,
    STALE_ERROR_TYPES,
    STALE_TASK_PROCESS_ERROR_TYPE,
    STALE_TASK_TIMEOUT_ERROR_TYPE,
    is_stale_error_type,
    mark_stale_arq_log,
    mark_stale_process_log,
    mark_stale_timeout_log,
)


def test_stale_error_types_matches_named_constants():
    assert STALE_ERROR_TYPES == {
        STALE_ARQ_JOB_ERROR_TYPE,
        STALE_TASK_PROCESS_ERROR_TYPE,
        STALE_TASK_TIMEOUT_ERROR_TYPE,
    }


def test_is_stale_error_type_accepts_all_three_types():
    for error_type in STALE_ERROR_TYPES:
        assert is_stale_error_type(error_type) is True


def test_is_stale_error_type_rejects_other_values():
    assert is_stale_error_type("RuntimeError") is False
    assert is_stale_error_type("") is False
    assert is_stale_error_type(None) is False


def test_mark_stale_arq_log_uses_the_shared_constant():
    log = TaskLog(task_name="alpha.run", pid=0, arq_job_id="job-1")
    now = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)

    mark_stale_arq_log(log, now=now, arq_status="not_found")

    assert log.error_type == STALE_ARQ_JOB_ERROR_TYPE
    assert is_stale_error_type(log.error_type)


def test_mark_stale_process_log_uses_the_shared_constant():
    log = TaskLog(task_name="alpha.run", pid=12345)
    now = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)

    mark_stale_process_log(log, now=now)

    assert log.error_type == STALE_TASK_PROCESS_ERROR_TYPE
    assert is_stale_error_type(log.error_type)


def test_mark_stale_timeout_log_uses_the_shared_constant():
    log = TaskLog(task_name="alpha.run", pid=0)
    now = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)

    mark_stale_timeout_log(log, now=now, timeout_seconds=60, grace_seconds=30)

    assert log.error_type == STALE_TASK_TIMEOUT_ERROR_TYPE
    assert is_stale_error_type(log.error_type)
