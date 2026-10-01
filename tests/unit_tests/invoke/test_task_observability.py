"""Unit tests for task observability helpers."""

from __future__ import annotations

import sys
import time
from datetime import datetime, timedelta, timezone
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock

import pytest
from repom.database import DatabaseManager
from sqlalchemy import event, select

from fast_domain.invoke.duplicate_guard import acquire_duplicate_guards
from fast_domain.invoke.health import build_task_health_rollups
from fast_domain.invoke.models import TaskLog, TaskStatus
from fast_domain.invoke.result_sanitization import sanitize_task_result
from fast_domain.invoke.stale_detection import get_arq_job_statuses


def test_duplicate_guard_skips_advisory_lock_for_sqlite():
    session = MagicMock()
    session.get_bind.return_value.dialect.name = "sqlite"

    with acquire_duplicate_guards(session, ["task:alpha", "task:alpha"]):
        pass

    session.execute.assert_not_called()


@pytest.fixture
def db_manager():
    return DatabaseManager()


@pytest.fixture
def task_logs_table(db_manager):
    with db_manager.get_sync_transaction() as session:
        TaskLog.__table__.drop(bind=session.bind, checkfirst=True)
        TaskLog.__table__.create(bind=session.bind, checkfirst=True)
    yield
    with db_manager.get_sync_transaction() as session:
        TaskLog.__table__.drop(bind=session.bind, checkfirst=True)


@pytest.mark.parametrize("task_count", [1, 10, 100])
def test_task_health_uses_one_windowed_query(
    db_manager,
    task_logs_table,
    task_count,
):
    base = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
    payloads = [{"name": f"task.{index}"} for index in range(task_count)]
    with db_manager.get_sync_transaction() as session:
        expected_latest_ids = {}
        for index, payload in enumerate(payloads):
            for run in range(3):
                log = TaskLog(
                    task_name=payload["name"],
                    status=TaskStatus.success.value,
                    error_type="",
                    message="",
                    pid=1000,
                    started_at=base + timedelta(minutes=run),
                    finished_at=base + timedelta(minutes=run, seconds=index + 1),
                    created_at=base + timedelta(minutes=run),
                )
                session.add(log)
                session.flush()
                expected_latest_ids[payload["name"]] = log.id

        query_count = 0

        def count_queries(*_args):
            nonlocal query_count
            query_count += 1

        event.listen(session.bind, "before_cursor_execute", count_queries)
        try:
            rows = build_task_health_rollups(
                session,
                task_payloads=payloads,
                window_hours=0,
                window_count=2,
            )
        finally:
            event.remove(session.bind, "before_cursor_execute", count_queries)

    assert query_count == 1
    assert [row["name"] for row in rows] == [payload["name"] for payload in payloads]
    assert all(row["runs"] == 2 for row in rows)
    assert {row["name"]: row["last_log_id"] for row in rows} == expected_latest_ids


@pytest.mark.run_benchmark
@pytest.mark.parametrize("task_count", [1, 10, 100])
def test_task_health_windowed_query_benchmark(
    db_manager,
    task_logs_table,
    record_property,
    task_count,
):
    base = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
    payloads = [{"name": f"task.{index}"} for index in range(task_count)]
    with db_manager.get_sync_transaction() as session:
        for payload in payloads:
            session.add(
                TaskLog(
                    task_name=payload["name"],
                    status=TaskStatus.success.value,
                    error_type="",
                    message="",
                    pid=1000,
                    started_at=base,
                    finished_at=base + timedelta(seconds=1),
                    created_at=base,
                )
            )
        session.flush()

        query_count = 0

        def count_queries(*_args):
            nonlocal query_count
            query_count += 1

        event.listen(session.bind, "before_cursor_execute", count_queries)
        try:
            started = time.perf_counter()
            for payload in payloads:
                session.scalars(
                    select(TaskLog)
                    .where(TaskLog.task_name == payload["name"])
                    .order_by(TaskLog.id.desc())
                    .limit(50)
                ).all()
            before_elapsed = time.perf_counter() - started
            before_query_count = query_count

            query_count = 0
            started = time.perf_counter()
            rows = build_task_health_rollups(
                session,
                task_payloads=payloads,
                window_hours=0,
            )
            after_elapsed = time.perf_counter() - started
            after_query_count = query_count
        finally:
            event.remove(session.bind, "before_cursor_execute", count_queries)

    record_property(f"task_health_{task_count}_tasks_before_query_count", before_query_count)
    record_property(f"task_health_{task_count}_tasks_before_latency_seconds", before_elapsed)
    record_property(f"task_health_{task_count}_tasks_after_query_count", after_query_count)
    record_property(f"task_health_{task_count}_tasks_after_latency_seconds", after_elapsed)
    assert before_query_count == task_count
    assert after_query_count == 1
    assert len(rows) == task_count


def test_sanitize_task_result_redacts_nested_strings_and_truncates():
    result = sanitize_task_result(
        {"token": "secret-token", "nested": {"password": "super-secret"}},
        max_chars=50,
    )

    assert result is not None
    assert result["_truncated"] is True
    assert "secret-token" not in result["json"]
    assert "super-secret" not in result["json"]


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
    repom_config_module.config = SimpleNamespace(
        redis=RedisConfig(host="localhost", port=6379, database=0, password="")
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
    redis_class.assert_called_once_with(
        host="localhost",
        port=6379,
        db=0,
        password=None,
    )
    assert redis_instance.pipeline.call_count == 1
    assert pipeline.execute.call_count == 1
    assert redis_instance.close.call_count == 1
