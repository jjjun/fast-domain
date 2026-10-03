from __future__ import annotations

import time
import warnings
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from invoke import Collection
from invoke import task as invoke_task
from sqlalchemy import event, select

from fast_domain.invoke import task as fast_domain_task
from fast_domain.invoke.diagnostics import TaskSummary
from fast_domain.invoke.health import (
    _fetch_full_window_logs,
    build_task_health_rollups,
    build_task_log_triage,
    cron_minute_slots,
    expected_cron_firings,
    get_task_health_payload,
    get_task_log_triage_payload,
    min_cron_interval,
    normalize_datetime,
)
from fast_domain.invoke.models import TaskLog, TaskStatus
from fast_domain.invoke.registry import (
    TaskRegistryNotReadyError,
    _collect_snapshot_from_collection,
)
from fast_domain.invoke.repository import TaskLogRepository

pytestmark = pytest.mark.usefixtures("clean_task_logs")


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


def _add_hourly_cron_successes(
    session,
    task_name: str,
    now: datetime,
) -> list[TaskLog]:
    current_hour = now.replace(minute=0, second=0, microsecond=0)
    return [
        _add_log(
            session,
            task_name,
            status=TaskStatus.success.value,
            started_at=current_hour - timedelta(hours=hours_ago),
            duration_sec=1,
        )
        for hours_ago in range(23, 0, -1)
    ]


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


def test_task_log_triage_excludes_cancellation_marked_log_from_error_logs(
    db_test
):
    now = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)
    with db_test() as session:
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


def test_task_log_triage_accepts_naive_now_as_utc(db_test):
    now = datetime(2026, 7, 1, 12, 0)
    aware_now = now.replace(tzinfo=timezone.utc)
    with db_test() as session:
        _add_log(
            session,
            "alpha.run",
            status=TaskStatus.running.value,
            started_at=aware_now - timedelta(hours=2),
            duration_sec=None,
        )

        naive_items = build_task_log_triage(
            session,
            task_payloads=[{"name": "alpha.run"}],
            window_hours=24,
            stuck_threshold_minutes=60,
            now=now,
        )
        aware_items = build_task_log_triage(
            session,
            task_payloads=[{"name": "alpha.run"}],
            window_hours=24,
            stuck_threshold_minutes=60,
            now=aware_now,
        )

    assert naive_items == aware_items
    assert naive_items[0]["warnings"][0]["type"] == "stuck_task_log"


def test_task_log_triage_reports_stuck_and_empty_error_diagnostics(
    db_test,
):
    now = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)
    with db_test() as session:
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


def test_task_log_triage_does_not_warn_without_explicit_limit(
    db_test
):
    """build_task_log_triage reads the full window via paginated repo.find()
    calls (see _fetch_full_window_logs); each call must carry an explicit
    limit so repom's "find() was called without a limit" RuntimeWarning never
    fires here.
    """
    now = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)
    with db_test() as session:
        _add_log(
            session,
            "alpha.run",
            status=TaskStatus.success.value,
            started_at=now - timedelta(minutes=5),
            duration_sec=1,
        )

        with warnings.catch_warnings():
            warnings.simplefilter("error", RuntimeWarning)
            items = build_task_log_triage(
                session,
                task_payloads=[{"name": "alpha.run"}],
                window_hours=24,
                now=now,
            )

    assert items[0]["runs"] == 1


def test_fetch_full_window_logs_pages_across_boundaries(db_test):
    """With a page_size smaller than the row count, keyset pagination must
    still return every row in the window, newest first, without duplicates
    or gaps at the page boundaries.
    """
    base = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)
    with db_test() as session:
        expected_ids = [
            _add_log(
                session,
                "alpha.run",
                status=TaskStatus.success.value,
                started_at=base + timedelta(minutes=index),
                duration_sec=1,
            ).id
            for index in range(5)
        ]

        repo = TaskLogRepository(session=session)
        with warnings.catch_warnings():
            warnings.simplefilter("error", RuntimeWarning)
            logs = _fetch_full_window_logs(
                repo,
                names=["alpha.run"],
                window_start=base - timedelta(hours=1),
                page_size=2,
            )

        assert [log.id for log in logs] == list(reversed(expected_ids))


def test_task_log_triage_reports_missing_cron_runs_and_success_mismatch(
    db_test,
):
    now = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)
    with db_test() as session:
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
        "expected": 3,
        "observed": 0,
        "delta": -3,
    }


def test_task_log_triage_credits_in_flight_cron_run_at_window_end(db_test):
    now = datetime(2026, 7, 1, 10, 0, 2, tzinfo=timezone.utc)
    with db_test() as session:
        _add_hourly_cron_successes(session, "alpha.run", now)
        _add_log(
            session,
            "alpha.run",
            status=TaskStatus.running.value,
            started_at=now - timedelta(seconds=1),
            duration_sec=None,
        )

        items = build_task_log_triage(
            session,
            task_payloads=[{"name": "alpha.run", "arq_cron": {"minute": 0}}],
            window_hours=24,
            stuck_threshold_minutes=60,
            now=now,
        )

    warning_types = {warning["type"] for warning in items[0]["warnings"]}
    assert "cron_success_count_mismatch" not in warning_types
    assert "missing_cron_runs" not in warning_types
    assert "stuck_task_log" not in warning_types


def test_task_log_triage_does_not_credit_finished_cron_failure(db_test):
    now = datetime(2026, 7, 1, 10, 0, 2, tzinfo=timezone.utc)
    with db_test() as session:
        _add_hourly_cron_successes(session, "alpha.run", now)
        _add_log(
            session,
            "alpha.run",
            status=TaskStatus.error.value,
            started_at=now - timedelta(seconds=1),
            duration_sec=1,
            error_type="RuntimeError",
        )

        items = build_task_log_triage(
            session,
            task_payloads=[{"name": "alpha.run", "arq_cron": {"minute": 0}}],
            window_hours=24,
            now=now,
        )

    warnings = {warning["type"]: warning for warning in items[0]["warnings"]}
    mismatch = warnings["cron_success_count_mismatch"]
    assert mismatch["count"] == 1
    assert mismatch["expected"] == 24
    assert mismatch["observed"] == 23
    assert mismatch["delta"] == -1
    assert "missing_cron_runs" not in warnings


def test_task_log_triage_does_not_credit_stuck_cron_run(db_test):
    now = datetime(2026, 7, 1, 10, 0, 2, tzinfo=timezone.utc)
    with db_test() as session:
        _add_hourly_cron_successes(session, "alpha.run", now)
        stuck = _add_log(
            session,
            "alpha.run",
            status=TaskStatus.running.value,
            started_at=now - timedelta(minutes=60, seconds=1),
            duration_sec=None,
        )
        stuck_id = stuck.id

        items = build_task_log_triage(
            session,
            task_payloads=[{"name": "alpha.run", "arq_cron": {"minute": 0}}],
            window_hours=24,
            stuck_threshold_minutes=60,
            now=now,
        )

    warnings = {warning["type"]: warning for warning in items[0]["warnings"]}
    assert warnings["stuck_task_log"]["log_ids"] == [stuck_id]
    mismatch = warnings["cron_success_count_mismatch"]
    assert mismatch["count"] == 1
    assert mismatch["expected"] == 24
    assert mismatch["observed"] == 23
    assert mismatch["delta"] == -1


def test_task_log_triage_reports_extra_manual_cron_success_as_long(db_test):
    now = datetime(2026, 7, 1, 10, 0, 2, tzinfo=timezone.utc)
    with db_test() as session:
        _add_hourly_cron_successes(session, "alpha.run", now)
        _add_log(
            session,
            "alpha.run",
            status=TaskStatus.success.value,
            started_at=now.replace(second=0, microsecond=0),
            duration_sec=1,
        )
        _add_log(
            session,
            "alpha.run",
            status=TaskStatus.success.value,
            started_at=now.replace(hour=9, minute=30, second=0, microsecond=0),
            duration_sec=1,
        )

        items = build_task_log_triage(
            session,
            task_payloads=[{"name": "alpha.run", "arq_cron": {"minute": 0}}],
            window_hours=24,
            now=now,
        )

    warnings = {warning["type"]: warning for warning in items[0]["warnings"]}
    mismatch = warnings["cron_success_count_mismatch"]
    assert mismatch["count"] == 1
    assert mismatch["expected"] == 24
    assert mismatch["observed"] == 25
    assert mismatch["delta"] == 1
    assert "missing_cron_runs" not in warnings


def test_task_log_triage_reports_stale_finalization_for_all_three_error_types(
    db_test,
):
    now = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)
    with db_test() as session:
        arq_log = _add_log(
            session,
            "alpha.run",
            status=TaskStatus.error.value,
            started_at=now - timedelta(minutes=30),
            duration_sec=1,
            error_type="StaleArqJob",
        )
        process_log = _add_log(
            session,
            "alpha.run",
            status=TaskStatus.error.value,
            started_at=now - timedelta(minutes=20),
            duration_sec=1,
            error_type="StaleTaskProcess",
        )
        timeout_log = _add_log(
            session,
            "alpha.run",
            status=TaskStatus.error.value,
            started_at=now - timedelta(minutes=10),
            duration_sec=1,
            error_type="StaleTaskTimeout",
        )
        arq_log_id = arq_log.id
        process_log_id = process_log.id
        timeout_log_id = timeout_log.id

        items = build_task_log_triage(
            session,
            task_payloads=[{"name": "alpha.run"}],
            window_hours=24,
            now=now,
        )

    stale_warnings = [
        warning for warning in items[0]["warnings"] if warning["type"] == "stale_finalization"
    ]
    by_error_type = {warning["error_type"]: warning for warning in stale_warnings}
    assert set(by_error_type) == {"StaleArqJob", "StaleTaskProcess", "StaleTaskTimeout"}
    assert by_error_type["StaleArqJob"]["log_ids"] == [arq_log_id]
    assert by_error_type["StaleTaskProcess"]["log_ids"] == [process_log_id]
    assert by_error_type["StaleTaskTimeout"]["log_ids"] == [timeout_log_id]


def test_task_log_triage_reports_scheduled_run_overdue_past_margin(
    db_test,
):
    now = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)
    with db_test() as session:
        stale_run = _add_log(
            session,
            "alpha.run",
            status=TaskStatus.success.value,
            started_at=now - timedelta(minutes=76),
            duration_sec=1,
        )
        stale_run_id = stale_run.id

        items = build_task_log_triage(
            session,
            task_payloads=[{"name": "alpha.run", "arq_cron": {"minute": 0}}],
            window_hours=24,
            now=now,
        )

    warnings = {warning["type"]: warning for warning in items[0]["warnings"]}
    assert warnings["scheduled_run_overdue"] == {
        "type": "scheduled_run_overdue",
        "count": 1,
        "log_ids": [stale_run_id],
    }


def test_task_log_triage_does_not_report_scheduled_run_overdue_inside_margin(
    db_test,
):
    now = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)
    with db_test() as session:
        _add_log(
            session,
            "alpha.run",
            status=TaskStatus.success.value,
            started_at=now - timedelta(minutes=70),
            duration_sec=1,
        )

        items = build_task_log_triage(
            session,
            task_payloads=[{"name": "alpha.run", "arq_cron": {"minute": 0}}],
            window_hours=24,
            now=now,
        )

    warning_types = {warning["type"] for warning in items[0]["warnings"]}
    assert "scheduled_run_overdue" not in warning_types


def test_task_log_triage_never_reports_scheduled_run_overdue_without_arq_cron(
    db_test,
):
    now = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)
    with db_test() as session:
        _add_log(
            session,
            "alpha.run",
            status=TaskStatus.success.value,
            started_at=now - timedelta(days=10),
            duration_sec=1,
        )

        items = build_task_log_triage(
            session,
            task_payloads=[{"name": "alpha.run"}],
            window_hours=24 * 30,
            now=now,
        )

    warning_types = {warning["type"] for warning in items[0]["warnings"]}
    assert "scheduled_run_overdue" not in warning_types


def test_cron_minute_slots_returns_full_range_when_value_is_none():
    assert cron_minute_slots(None, minimum=0, maximum=3) == {0, 1, 2, 3}


def test_cron_minute_slots_normalizes_single_and_collection_values():
    assert cron_minute_slots(5, minimum=0, maximum=59) == {5}
    assert cron_minute_slots({9, 10, 11}, minimum=0, maximum=23) == {9, 10, 11}


def test_cron_minute_slots_rejects_out_of_range_or_non_numeric_values():
    assert cron_minute_slots(60, minimum=0, maximum=59) is None
    assert cron_minute_slots(True, minimum=0, maximum=59) is None
    assert cron_minute_slots("not-a-number", minimum=0, maximum=59) is None


def test_expected_cron_firings_accepts_naive_window_as_utc():
    window_start = datetime(2026, 7, 1, 9, 0, 30)
    window_end = datetime(2026, 7, 1, 12, 0)
    aware_window_start = window_start.replace(tzinfo=timezone.utc)
    aware_window_end = window_end.replace(tzinfo=timezone.utc)
    arq_cron = {"hour": {9, 10, 11}, "minute": 0}

    assert expected_cron_firings(
        arq_cron,
        window_start=window_start,
        window_end=window_end,
    ) == expected_cron_firings(
        arq_cron,
        window_start=aware_window_start,
        window_end=aware_window_end,
    ) == 2


def test_normalize_datetime_is_public_and_assumes_naive_values_are_utc():
    naive = datetime(2026, 7, 1, 9, 0)
    aware = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)

    assert normalize_datetime(naive) == aware
    assert normalize_datetime(aware) is aware


def test_min_cron_interval_returns_none_without_arq_cron():
    assert min_cron_interval(None) is None
    assert min_cron_interval({}) is None


def test_min_cron_interval_returns_a_day_for_a_single_daily_slot():
    assert min_cron_interval({"hour": 3, "minute": 15}) == timedelta(days=1)


def test_min_cron_interval_returns_the_smallest_gap_between_firings():
    assert min_cron_interval({"hour": {9, 10, 11}, "minute": 0}) == timedelta(hours=1)


def test_min_cron_interval_returns_none_for_unparseable_cron_values():
    assert min_cron_interval({"hour": "not-a-number", "minute": 0}) is None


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
