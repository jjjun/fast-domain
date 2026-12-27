from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from invoke import Collection
from invoke import task as invoke_task
from sqlalchemy import event, select

from fast_domain.invoke import task as fast_domain_task
from fast_domain.invoke.diagnostics import TaskSummary

# get_task_log_triage_payload is defined in fast_domain.invoke.triage. It is
# imported from fast_domain.invoke.health here on purpose: downstream projects
# import it from that module, and this keeps that import under test.
from fast_domain.invoke.health import (
    build_task_health_rollups,
    get_task_health_payload,
    get_task_log_triage_payload,
    normalize_datetime,
)
from fast_domain.invoke.models import TaskLog, TaskStatus
from fast_domain.invoke.registry import (
    TaskRegistryNotReadyError,
    _collect_snapshot_from_collection,
)
from tests.support.invoke import add_task_log as _add_log

pytestmark = pytest.mark.usefixtures("clean_task_logs")


def test_task_health_aggregates_recent_logs(db_test):
    base = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
    with db_test() as session:
        _add_log(
            session,
            "alpha.run",
            status=TaskStatus.success.value,
            started_at=base,
            duration_sec=4,
            message="large body should not be returned",
        )
        failed = _add_log(
            session,
            "alpha.run",
            status=TaskStatus.error.value,
            started_at=base + timedelta(minutes=5),
            duration_sec=6,
            error_type="ValueError",
            message="boom",
        )
        failed_id = failed.id

        rows = build_task_health_rollups(
            session,
            task_payloads=[
                {
                    "name": "alpha.run",
                    "doc": "Alpha task.\nMore details.",
                    "arq_cron": {"hour": 3, "minute": 0},
                }
            ],
            window_hours=0,
            window_count=10,
        )

    assert rows == [
        {
            "name": "alpha.run",
            "doc": "Alpha task.\nMore details.",
            "short_description": "Alpha task.",
            "api_enabled": False,
            "arq_cron": {"hour": 3, "minute": 0},
            "arq_random": None,
            "expected_outcome": None,
            "last_status": "error",
            "last_run_at": base + timedelta(minutes=5),
            "last_duration_sec": 6.0,
            "last_log_id": failed_id,
            "runs": 2,
            "successes": 1,
            "errors": 1,
            "error_rate": 0.5,
            "last_error_type": "ValueError",
            "avg_duration_sec": 5.0,
            "max_duration_sec": 6.0,
            "timeout_budget_sec": None,
            "near_timeout": False,
            "has_anomaly": True,
            "reason": "last_status=error; error_rate=50%",
            "worst_log_id": failed_id,
        }
    ]
    assert "message" not in rows[0]
    assert "option_json" not in rows[0]


def test_task_health_flags_near_timeout_from_arq_job(db_test):
    @invoke_task
    def slow(c):
        pass

    slow.arq_job = {"timeout": 10}

    with db_test() as session:
        timed_out = _add_log(
            session,
            "slow",
            status=TaskStatus.error.value,
            started_at=datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc),
            duration_sec=9.2,
            error_type="CancelledError",
        )
        timed_out_id = timed_out.id

        rows = build_task_health_rollups(
            session,
            task_payloads=[{"name": "slow"}],
            tasks_by_name={"slow": slow},
            window_hours=0,
        )

    assert rows[0]["timeout_budget_sec"] == 10.0
    assert rows[0]["near_timeout"] is True
    assert "near_timeout" in rows[0]["reason"]
    assert rows[0]["worst_log_id"] == timed_out_id


def test_task_health_uses_expected_outcome_result_summary(db_test):
    base = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
    with db_test() as session:
        _add_log(
            session,
            "sync.items",
            status=TaskStatus.success.value,
            started_at=base,
            duration_sec=2,
            result={"processed": 0, "mismatches": 0},
        )
        newest = _add_log(
            session,
            "sync.items",
            status=TaskStatus.success.value,
            started_at=base + timedelta(minutes=5),
            duration_sec=3,
            result={"processed": 0, "mismatches": 0},
        )
        newest_id = newest.id

        rows = build_task_health_rollups(
            session,
            task_payloads=[
                {
                    "name": "sync.items",
                    "expected_outcome": {
                        "expects_processed_gt_zero": True,
                        "consecutive_zero_runs": 2,
                        "no_mismatches": True,
                    },
                }
            ],
            window_hours=0,
        )

    assert rows[0]["has_anomaly"] is True
    assert rows[0]["reason"] == "processed=0 for 2 run(s)"
    assert rows[0]["worst_log_id"] == newest_id


def test_task_health_flags_opt_in_result_anomaly(db_test):
    with db_test() as session:
        anomalous = _add_log(
            session,
            "sync.items",
            status=TaskStatus.success.value,
            started_at=datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc),
            duration_sec=2,
            result={"has_anomaly": True},
        )
        anomalous_id = anomalous.id

        rows = build_task_health_rollups(
            session,
            task_payloads=[
                {
                    "name": "sync.items",
                    "expected_outcome": {"flag_result_anomaly": True},
                }
            ],
            window_hours=0,
        )

    assert rows[0]["has_anomaly"] is True
    assert rows[0]["reason"] == "result_has_anomaly"
    assert rows[0]["worst_log_id"] == anomalous_id


def test_task_health_flags_task_summary_result_anomaly(db_test):
    summary = TaskSummary("sync.items")
    summary.add_count("errors", 3)

    with db_test() as session:
        anomalous = _add_log(
            session,
            "sync.items",
            status=TaskStatus.success.value,
            started_at=datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc),
            duration_sec=2,
            result=summary.to_dict(),
        )
        anomalous_id = anomalous.id

        rows = build_task_health_rollups(
            session,
            task_payloads=[
                {
                    "name": "sync.items",
                    "expected_outcome": {"flag_result_anomaly": True},
                }
            ],
            window_hours=0,
        )

    assert rows[0]["has_anomaly"] is True
    assert rows[0]["reason"] == "result_has_anomaly"
    assert rows[0]["worst_log_id"] == anomalous_id


def test_task_health_excludes_cancellation_marked_log_from_errors(
    db_test
):
    base = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
    with db_test() as session:
        _add_log(
            session,
            "alpha.run",
            status=TaskStatus.success.value,
            started_at=base,
            duration_sec=4,
        )
        _add_log(
            session,
            "alpha.run",
            status=TaskStatus.error.value,
            started_at=base + timedelta(minutes=5),
            duration_sec=3,
            error_type="CancelledError",
            cancellation={"cancelled": True, "timed_out": False},
        )

        rows = build_task_health_rollups(
            session,
            task_payloads=[{"name": "alpha.run"}],
            window_hours=0,
            window_count=10,
        )

    assert rows[0]["runs"] == 2
    assert rows[0]["successes"] == 1
    assert rows[0]["errors"] == 0
    assert rows[0]["error_rate"] == 0.0


def test_task_health_first_error_log_id_skips_cancellation_marked_log(
    db_test
):
    base = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
    with db_test() as session:
        genuine = _add_log(
            session,
            "alpha.run",
            status=TaskStatus.error.value,
            started_at=base,
            duration_sec=1,
            error_type="RuntimeError",
        )
        genuine_id = genuine.id
        _add_log(
            session,
            "alpha.run",
            status=TaskStatus.error.value,
            started_at=base + timedelta(minutes=5),
            duration_sec=1,
            error_type="CancelledError",
            cancellation={"cancelled": True, "timed_out": False},
        )
        _add_log(
            session,
            "alpha.run",
            status=TaskStatus.success.value,
            started_at=base + timedelta(minutes=10),
            duration_sec=1,
        )

        rows = build_task_health_rollups(
            session,
            task_payloads=[{"name": "alpha.run"}],
            window_hours=0,
            window_count=10,
        )

    assert rows[0]["errors"] == 1
    assert rows[0]["worst_log_id"] == genuine_id
    assert "error_rate=33%" in rows[0]["reason"]


def test_task_health_anomalies_skip_cancellation_marked_newest_log(
    db_test
):
    base = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
    with db_test() as session:
        _add_log(
            session,
            "alpha.run",
            status=TaskStatus.success.value,
            started_at=base,
            duration_sec=4,
        )
        _add_log(
            session,
            "alpha.run",
            status=TaskStatus.error.value,
            started_at=base + timedelta(minutes=5),
            duration_sec=3,
            error_type="CancelledError",
            cancellation={"cancelled": True, "timed_out": False},
        )

        rows = build_task_health_rollups(
            session,
            task_payloads=[{"name": "alpha.run"}],
            window_hours=0,
            window_count=10,
        )

    assert rows[0]["errors"] == 0
    assert rows[0]["error_rate"] == 0.0
    assert rows[0]["has_anomaly"] is False
    assert rows[0]["reason"] == ""
    assert rows[0]["worst_log_id"] is None


def test_task_health_near_timeout_flags_real_timeout_cancellation(
    db_test
):
    base = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
    with db_test() as session:
        timed_out = _add_log(
            session,
            "alpha.run",
            status=TaskStatus.error.value,
            started_at=base,
            duration_sec=1,
            error_type="TimeoutError",
            cancellation={"cancelled": True, "timed_out": True},
        )
        timed_out_id = timed_out.id

        rows = build_task_health_rollups(
            session,
            task_payloads=[{"name": "alpha.run"}],
            window_hours=0,
            window_count=10,
        )

    assert rows[0]["near_timeout"] is True
    assert "near_timeout" in rows[0]["reason"]
    assert rows[0]["worst_log_id"] == timed_out_id


def test_normalize_datetime_is_public_and_assumes_naive_values_are_utc():
    naive = datetime(2026, 7, 1, 9, 0)
    aware = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)

    assert normalize_datetime(naive) == aware
    assert normalize_datetime(aware) is aware


def test_task_health_only_anomalies_filter(db_test):
    with db_test() as session:
        _add_log(
            session,
            "healthy",
            status=TaskStatus.success.value,
            started_at=datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc),
            duration_sec=1,
        )
        _add_log(
            session,
            "broken",
            status=TaskStatus.error.value,
            started_at=datetime(2026, 7, 1, 9, 5, tzinfo=timezone.utc),
            duration_sec=1,
            error_type="RuntimeError",
        )

        rows = build_task_health_rollups(
            session,
            task_payloads=[{"name": "healthy"}, {"name": "broken"}],
            only_anomalies=True,
            window_hours=0,
        )

    assert [row["name"] for row in rows] == ["broken"]


def test_task_health_name_filter_and_no_logs(db_test):
    with db_test() as session:
        rows = build_task_health_rollups(
            session,
            task_payloads=[{"name": "alpha.run"}, {"name": "beta.run"}],
            task_name="beta",
            window_hours=0,
        )

    assert len(rows) == 1
    assert rows[0]["name"] == "beta.run"
    assert rows[0]["runs"] == 0
    assert rows[0]["has_anomaly"] is False


def test_task_health_payload_lazily_refreshes_registry(monkeypatch):
    calls = []

    def fake_get_task_registry():
        calls.append("get")
        raise TaskRegistryNotReadyError("Task registry has not been built yet")

    def fake_refresh_task_registry():
        calls.append("refresh")
        return SimpleNamespace(health_metadata_payload=[], tasks_by_name={})

    monkeypatch.setattr(
        "fast_domain.invoke.health.get_task_registry",
        fake_get_task_registry,
    )
    monkeypatch.setattr(
        "fast_domain.invoke.health.refresh_task_registry",
        fake_refresh_task_registry,
    )

    result = get_task_health_payload()

    assert result == {"total": 0, "items": []}
    assert calls == ["get", "refresh"]


def test_task_health_and_triage_include_tracked_scheduled_tasks(
    monkeypatch,
    db_test,
):
    @fast_domain_task(track=True, arq_cron={"minute": 0})
    def tracked_empty(c):
        pass

    @fast_domain_task(track=True, arq_cron={"minute": 0})
    def tracked_error(c):
        pass

    @fast_domain_task(track=False, arq_cron={"minute": 0})
    def untracked_cron(c):
        pass

    @fast_domain_task(track=True, api_enabled=True)
    def api_task(c):
        pass

    @fast_domain_task(track=True, arq_random={"runs": 2, "window": "1d"})
    def tracked_random(c):
        pass

    collection = Collection("test")
    collection.add_task(tracked_empty, name="tracked-empty")
    collection.add_task(tracked_error, name="tracked-error")
    collection.add_task(untracked_cron, name="untracked-cron")
    collection.add_task(api_task, name="api-task")
    collection.add_task(tracked_random, name="tracked-random")
    snapshot = _collect_snapshot_from_collection(collection)
    monkeypatch.setattr("fast_domain.invoke.health.get_task_registry", lambda: snapshot)
    monkeypatch.setattr(
        "fast_domain.invoke.health.get_reusable_sync_transaction",
        lambda: db_test(),
    )
    monkeypatch.setattr("fast_domain.invoke.triage.get_task_registry", lambda: snapshot)
    monkeypatch.setattr(
        "fast_domain.invoke.triage.get_reusable_sync_transaction",
        lambda: db_test(),
    )

    now = datetime.now(timezone.utc)
    with db_test() as session:
        _add_log(
            session,
            "tracked-error",
            status=TaskStatus.error.value,
            started_at=now - timedelta(minutes=5),
            duration_sec=1,
            error_type="RuntimeError",
            message="task failed",
        )

    health = get_task_health_payload(window_hours=0)
    triage = get_task_log_triage_payload(window_hours=24)
    health_by_name = {row["name"]: row for row in health["items"]}
    triage_by_name = {row["name"]: row for row in triage["items"]}
    expected_names = {"tracked-empty", "tracked-error", "api-task", "tracked-random"}

    assert set(health_by_name) == expected_names
    assert set(triage_by_name) == expected_names
    assert "untracked-cron" not in health_by_name
    assert "untracked-cron" not in triage_by_name
    assert {name: health_by_name[name]["api_enabled"] for name in expected_names} == {
        "tracked-empty": False,
        "tracked-error": False,
        "api-task": True,
        "tracked-random": False,
    }
    assert {name: triage_by_name[name]["api_enabled"] for name in expected_names} == {
        "tracked-empty": False,
        "tracked-error": False,
        "api-task": True,
        "tracked-random": False,
    }
    assert health_by_name["tracked-error"]["errors"] == 1
    assert triage_by_name["tracked-error"]["errors"] == 1
    assert any(
        warning["type"] == "missing_cron_runs"
        for warning in triage_by_name["tracked-empty"]["warnings"]
    )


@pytest.mark.parametrize("task_count", [1, 10, 100], ids=["one-task", "ten-tasks", "one-hundred-tasks"])
def test_task_health_uses_one_windowed_query(
    db_test,
    task_count,
):
    base = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
    payloads = [{"name": f"task.{index}"} for index in range(task_count)]
    with db_test() as session:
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
@pytest.mark.parametrize("task_count", [1, 10, 100], ids=["one-task", "ten-tasks", "one-hundred-tasks"])
def test_task_health_windowed_query_benchmark(
    db_test,
    record_property,
    task_count,
):
    base = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
    payloads = [{"name": f"task.{index}"} for index in range(task_count)]
    with db_test() as session:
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
