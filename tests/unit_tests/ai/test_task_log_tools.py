"""Unit tests for built-in read-only task log MCP tools.

These exercise the tool handlers directly (no MCP transport) and assert parity
with the REST serialization (`TaskLog.to_dict()`).
"""

from __future__ import annotations

import pytest
from repom.database import _db_manager, get_reusable_sync_transaction

from fast_domain.ai.tools.task_logs import (
    get_task_log,
    list_task_health,
    list_task_logs,
    summarize_task_log_failures,
)
from fast_domain.invoke.models import TaskLog
from fast_domain.invoke.repository import TaskLogRepository


@pytest.fixture
def task_logs_table():
    """Isolate task_logs rows by recreating the table around each test."""
    with _db_manager.get_sync_transaction() as session:
        TaskLog.__table__.drop(bind=session.bind, checkfirst=True)
        TaskLog.__table__.create(bind=session.bind, checkfirst=True)
    yield
    with _db_manager.get_sync_transaction() as session:
        TaskLog.__table__.drop(bind=session.bind, checkfirst=True)


def _seed_logs() -> dict[str, int]:
    """Create a small set of task logs and return name -> id."""
    ids: dict[str, int] = {}
    with get_reusable_sync_transaction() as session:
        repo = TaskLogRepository(session=session)
        success = repo.create_task_log("alpha.run", status="success")
        success.message = "all good"
        repo.save(success)

        failed = repo.create_task_log("alpha.run", status="error")
        failed.error_type = "ValueError"
        failed.message = "boom"
        failed.option_json = {"traceback": "Traceback...\nValueError: boom"}
        repo.save(failed)

        other = repo.create_task_log("beta.sync", status="error")
        other.error_type = "KeyError"
        repo.save(other)

        session.flush()
        ids = {
            "success": success.id,
            "failed": failed.id,
            "other": other.id,
        }
    return ids


def _to_dict(log_id: int) -> dict:
    with get_reusable_sync_transaction() as session:
        repo = TaskLogRepository(session=session)
        return repo.get_by_id(log_id).to_dict()


def test_list_task_logs_returns_serialized_shape_with_parity(task_logs_table):
    ids = _seed_logs()

    result = list_task_logs({"task_name": "alpha.run"})

    assert result["total"] == 2
    returned_ids = {item["id"] for item in result["items"]}
    assert returned_ids == {ids["success"], ids["failed"]}

    # Parity with REST serialization for an equivalent filter.
    by_id = {item["id"]: item for item in result["items"]}
    assert by_id[ids["failed"]] == _to_dict(ids["failed"])


def test_list_task_logs_status_filter(task_logs_table):
    ids = _seed_logs()

    result = list_task_logs({"status": "error"})

    returned_ids = {item["id"] for item in result["items"]}
    assert returned_ids == {ids["failed"], ids["other"]}


def test_list_task_logs_pattern_exclusion(task_logs_table):
    _seed_logs()

    result = list_task_logs({"exclude_task_name_patterns": ["alpha.*"]})

    names = {item["task_name"] for item in result["items"]}
    assert names == {"beta.sync"}


def test_get_task_log_includes_error_investigation_fields(task_logs_table):
    ids = _seed_logs()

    result = get_task_log({"log_id": ids["failed"]})

    assert result["found"] is True
    item = result["item"]
    assert item == _to_dict(ids["failed"])
    assert item["message"] == "boom"
    assert item["error_type"] == "ValueError"
    assert item["option_json"]["traceback"].startswith("Traceback")
    assert item["has_error"] is True


def test_get_task_log_missing_returns_not_found(task_logs_table):
    result = get_task_log({"log_id": 999999})
    assert result == {"found": False, "log_id": 999999, "item": None}


def test_summarize_groups_by_status_and_error_type(task_logs_table):
    _seed_logs()

    summary = summarize_task_log_failures({"window_hours": 24})

    assert summary["scanned"] == 3
    assert summary["by_status"] == {"success": 1, "error": 2}
    assert summary["by_error_type"] == {"ValueError": 1, "KeyError": 1}


def test_summarize_respects_task_name_filter(task_logs_table):
    _seed_logs()

    summary = summarize_task_log_failures({"task_name": "alpha.run"})

    assert summary["scanned"] == 2
    assert summary["by_status"] == {"success": 1, "error": 1}
    assert summary["by_error_type"] == {"ValueError": 1}


def test_list_task_health_delegates_to_health_service(monkeypatch):
    calls = []

    def fake_get_task_health_payload(**kwargs):
        calls.append(kwargs)
        return {"total": 0, "items": []}

    monkeypatch.setattr(
        "fast_domain.ai.tools.task_logs.get_task_health_payload",
        fake_get_task_health_payload,
    )

    result = list_task_health(
        {
            "task_name": "alpha",
            "only_anomalies": True,
            "window_hours": 12,
            "window_count": 20,
        }
    )

    assert result == {"total": 0, "items": []}
    assert calls == [
        {
            "task_name": "alpha",
            "only_anomalies": True,
            "window_hours": 12,
            "window_count": 20,
        }
    ]
