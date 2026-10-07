"""Unit tests for stale-state finalization error-type constants."""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from fast_domain.invoke.duplicate_guard import acquire_duplicate_guards
from fast_domain.invoke.models import TaskLog
from fast_domain.invoke.stale_detection import (
    STALE_ARQ_JOB_ERROR_TYPE,
    STALE_TASK_PROCESS_ERROR_TYPE,
    STALE_TASK_TIMEOUT_ERROR_TYPE,
    get_arq_job_statuses,
    is_stale_error_type,
    mark_stale_arq_log,
    mark_stale_process_log,
    mark_stale_timeout_log,
)


def test_is_stale_error_type_rejects_other_values():
    assert is_stale_error_type("RuntimeError") is False
    assert is_stale_error_type("") is False
    assert is_stale_error_type(None) is False


@pytest.mark.parametrize(
    ("marker", "log_fields", "marker_kwargs", "expected_error_type"),
    [
        pytest.param(
            mark_stale_arq_log,
            {"pid": 0, "arq_job_id": "job-1"},
            {"arq_status": "not_found"},
            STALE_ARQ_JOB_ERROR_TYPE,
            id="arq-job",
        ),
        pytest.param(
            mark_stale_process_log,
            {"pid": 12345},
            {},
            STALE_TASK_PROCESS_ERROR_TYPE,
            id="process",
        ),
        pytest.param(
            mark_stale_timeout_log,
            {"pid": 0},
            {"timeout_seconds": 60, "grace_seconds": 30},
            STALE_TASK_TIMEOUT_ERROR_TYPE,
            id="timeout",
        ),
    ],
)
def test_mark_stale_log_uses_the_shared_constant(
    marker,
    log_fields,
    marker_kwargs,
    expected_error_type,
):
    log = TaskLog(task_name="alpha.run", **log_fields)
    now = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)

    marker(log, now=now, **marker_kwargs)

    assert log.error_type == expected_error_type
    assert is_stale_error_type(log.error_type)


def test_duplicate_guard_skips_advisory_lock_for_sqlite():
    session = MagicMock()
    session.get_bind.return_value.dialect.name = "sqlite"

    with acquire_duplicate_guards(session, ["task:alpha", "task:alpha"]):
        pass

    session.execute.assert_not_called()



def test_get_arq_job_statuses_uses_one_redis_client_and_pipeline(monkeypatch):
    from repom.redis import RedisConfig

    jobs_module = ModuleType("arq.jobs")
    jobs_module.default_queue_name = "arq:queue"
    jobs_module.in_progress_key_prefix = "arq:in-progress:"
    jobs_module.result_key_prefix = "arq:result:"
    jobs_module.timestamp_ms = lambda: 100
    redis_module = ModuleType("redis")
    redis_class = MagicMock()
    redis_module.Redis = redis_class
    redis_instance = redis_class.return_value
    pipeline = MagicMock()
    pipeline.__enter__.return_value = pipeline
    pipeline.execute.return_value = [0, 0, 101, 0, 1, None, 1, 0, None]
    redis_instance.pipeline.return_value = pipeline
    repom_config_module = ModuleType("repom.config")
    redis_config = RedisConfig(host="localhost", port=6379, database=0, password="")
    repom_config_module.config = SimpleNamespace(
        redis=redis_config,
        redis_connection_kwargs=Mock(return_value=redis_config.connection_kwargs()),
    )
    monkeypatch.setitem(sys.modules, "arq.jobs", jobs_module)
    monkeypatch.setitem(sys.modules, "redis", redis_module)
    monkeypatch.setitem(sys.modules, "repom.config", repom_config_module)

    statuses = get_arq_job_statuses(["deferred", "running", "complete"])

    assert statuses == {
        "deferred": "deferred",
        "running": "in_progress",
        "complete": "complete",
    }
    assert redis_class.call_count == 1
    repom_config_module.config.redis_connection_kwargs.assert_called_once_with()
    redis_class.assert_called_once_with(
        host="localhost",
        port=6379,
        db=0,
        password=None,
    )
    assert redis_instance.pipeline.call_count == 1
    assert pipeline.execute.call_count == 1
    assert redis_instance.close.call_count == 1


def test_get_arq_job_statuses_propagates_redis_policy_error(monkeypatch):
    jobs_module = ModuleType("arq.jobs")
    jobs_module.default_queue_name = "arq:queue"
    jobs_module.in_progress_key_prefix = "arq:in-progress:"
    jobs_module.result_key_prefix = "arq:result:"
    jobs_module.timestamp_ms = lambda: 100
    redis_module = ModuleType("redis")
    redis_class = MagicMock()
    redis_module.Redis = redis_class
    repom_config_module = ModuleType("repom.config")
    repom_config_module.config = SimpleNamespace(
        redis_connection_kwargs=Mock(
            side_effect=ValueError(
                "A non-local Redis host is not allowed in prod without setting "
                "REDIS_ALLOW_INSECURE_REMOTE=true"
            )
        )
    )
    monkeypatch.setitem(sys.modules, "arq.jobs", jobs_module)
    monkeypatch.setitem(sys.modules, "redis", redis_module)
    monkeypatch.setitem(sys.modules, "repom.config", repom_config_module)

    with pytest.raises(ValueError, match="REDIS_ALLOW_INSECURE_REMOTE=true"):
        get_arq_job_statuses(["job-1"])

    redis_class.assert_not_called()
