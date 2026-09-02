from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from invoke import task as invoke_task
from repom.database import DatabaseManager

from fast_domain.invoke.health import (
    build_task_health_rollups,
    build_task_log_triage,
    get_task_health_payload,
)
from fast_domain.invoke.models import TaskLog, TaskStatus
from fast_domain.invoke.registry import TaskRegistryNotReadyError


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


def _add_log(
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


def test_task_health_aggregates_recent_logs(db_manager, task_logs_table):
    base = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
    with db_manager.get_sync_transaction() as session:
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


def test_task_health_flags_near_timeout_from_arq_job(db_manager, task_logs_table):
    @invoke_task
    def slow(c):
        pass

    slow.arq_job = {"timeout": 10}

    with db_manager.get_sync_transaction() as session:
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


def test_task_health_uses_expected_outcome_result_summary(db_manager, task_logs_table):
    base = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
    with db_manager.get_sync_transaction() as session:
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


def test_task_health_flags_opt_in_result_anomaly(db_manager, task_logs_table):
    with db_manager.get_sync_transaction() as session:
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


def test_task_health_excludes_cancellation_marked_log_from_errors(
    db_manager, task_logs_table
):
    base = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
    with db_manager.get_sync_transaction() as session:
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
    db_manager, task_logs_table
):
    base = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
    with db_manager.get_sync_transaction() as session:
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
    db_manager, task_logs_table
):
    base = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
    with db_manager.get_sync_transaction() as session:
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
    db_manager, task_logs_table
):
    base = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
    with db_manager.get_sync_transaction() as session:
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


def test_task_log_triage_excludes_cancellation_marked_log_from_error_logs(
    db_manager, task_logs_table
):
    now = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)
    with db_manager.get_sync_transaction() as session:
        _add_log(
            session,
            "alpha.run",
            status=TaskStatus.error.value,
            started_at=now - timedelta(minutes=5),
            duration_sec=1,
            error_type="CancelledError",
            cancellation={"cancelled": True, "timed_out": False},
        )
        genuine = _add_log(
            session,
            "alpha.run",
            status=TaskStatus.error.value,
            started_at=now - timedelta(minutes=3),
            duration_sec=1,
            error_type="RuntimeError",
        )
        genuine_id = genuine.id

        items = build_task_log_triage(
            session,
            task_payloads=[{"name": "alpha.run"}],
            window_hours=24,
            now=now,
        )

    assert items[0]["error_log_ids"] == [genuine_id]
    assert items[0]["errors"] == 1


def test_task_log_triage_reports_stuck_and_empty_error_diagnostics(
    db_manager,
    task_logs_table,
):
    now = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)
    with db_manager.get_sync_transaction() as session:
        stuck = _add_log(
            session,
            "alpha.run",
            status=TaskStatus.running.value,
            started_at=now - timedelta(hours=2),
            duration_sec=None,
        )
        stuck_id = stuck.id
        empty_error = _add_log(
            session,
            "alpha.run",
            status=TaskStatus.error.value,
            started_at=now - timedelta(minutes=5),
            duration_sec=1,
        )
        empty_error_id = empty_error.id

        items = build_task_log_triage(
            session,
            task_payloads=[{"name": "alpha.run"}],
            window_hours=24,
            now=now,
        )

    warnings = {warning["type"]: warning for warning in items[0]["warnings"]}
    assert warnings["stuck_task_log"] == {
        "type": "stuck_task_log",
        "count": 1,
        "log_ids": [stuck_id],
    }
    assert warnings["empty_error_diagnostics"] == {
        "type": "empty_error_diagnostics",
        "count": 1,
        "log_ids": [empty_error_id],
    }
    assert items[0]["error_log_ids"] == [empty_error_id]


def test_task_log_triage_reports_missing_cron_runs_and_success_mismatch(
    db_manager,
    task_logs_table,
):
    now = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)
    with db_manager.get_sync_transaction() as session:
        failed = _add_log(
            session,
            "alpha.run",
            status=TaskStatus.error.value,
            started_at=datetime(2026, 7, 1, 10, 0, tzinfo=timezone.utc),
            duration_sec=1,
            error_type="RuntimeError",
        )
        failed_id = failed.id

        items = build_task_log_triage(
            session,
            task_payloads=[
                {"name": "alpha.run", "arq_cron": {"hour": {9, 10, 11}, "minute": 0}}
            ],
            window_hours=3,
            now=now,
        )

    warnings = {warning["type"]: warning for warning in items[0]["warnings"]}
    assert warnings["missing_cron_runs"] == {
        "type": "missing_cron_runs",
        "count": 2,
        "log_ids": [failed_id],
    }
    assert warnings["cron_success_count_mismatch"] == {
        "type": "cron_success_count_mismatch",
        "count": 3,
        "log_ids": [failed_id],
    }


def test_task_health_only_anomalies_filter(db_manager, task_logs_table):
    with db_manager.get_sync_transaction() as session:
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


def test_task_health_name_filter_and_no_logs(db_manager, task_logs_table):
    with db_manager.get_sync_transaction() as session:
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


def test_task_health_payload_lazily_refreshes_registry(monkeypatch, task_logs_table):
    calls = []

    def fake_get_task_registry():
        calls.append("get")
        raise TaskRegistryNotReadyError("Task registry has not been built yet")

    def fake_refresh_task_registry():
        calls.append("refresh")
        return SimpleNamespace(api_metadata_payload=[], tasks_by_name={})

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
