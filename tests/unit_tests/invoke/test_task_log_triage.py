from __future__ import annotations

import warnings
from datetime import datetime, timedelta, timezone

import pytest

from fast_domain.invoke.models import TaskLog, TaskStatus
from fast_domain.invoke.repository import TaskLogRepository
from fast_domain.invoke.triage import (
    _fetch_full_window_logs,
    build_task_log_triage,
    cron_minute_slots,
    expected_cron_firings,
    min_cron_interval,
)
from tests.support.invoke import add_task_log as _add_log

pytestmark = pytest.mark.usefixtures("clean_task_logs")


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


def test_min_cron_interval_returns_none_without_arq_cron():
    assert min_cron_interval(None) is None
    assert min_cron_interval({}) is None


def test_min_cron_interval_returns_a_day_for_a_single_daily_slot():
    assert min_cron_interval({"hour": 3, "minute": 15}) == timedelta(days=1)


def test_min_cron_interval_returns_the_smallest_gap_between_firings():
    assert min_cron_interval({"hour": {9, 10, 11}, "minute": 0}) == timedelta(hours=1)


def test_min_cron_interval_returns_none_for_unparseable_cron_values():
    assert min_cron_interval({"hour": "not-a-number", "minute": 0}) is None
