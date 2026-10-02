from __future__ import annotations

from datetime import datetime, timezone

from repom.database import get_reusable_sync_transaction

from fast_domain.errorlog.triage import _fetch_triage_rows, summarize_error_log_groups
from tests.support.invoke import seed_error_log


class _CapturingSession:
    """Records the statement passed to execute() without touching a real DB."""

    def __init__(self):
        self.statement = None

    def execute(self, stmt):
        self.statement = stmt
        return []


def test_fetch_triage_rows_selects_only_structured_columns():
    session = _CapturingSession()

    rows = _fetch_triage_rows(session, occurred_at_from=datetime.now(timezone.utc))

    assert rows == []
    selected_columns = set(session.statement.selected_columns.keys())
    assert selected_columns == {
        "id",
        "source",
        "kind",
        "error_type",
        "logger_name",
        "status_code",
        "context_json",
    }
    assert "message" not in selected_columns
    assert "traceback" not in selected_columns


def test_summarize_error_log_groups_groups_by_composite_key(clean_error_logs):
    id_a1 = seed_error_log(path="/api/a/1", route="/api/a/{id}")
    id_a2 = seed_error_log(path="/api/a/2", route="/api/a/{id}")
    id_b = seed_error_log(path="/api/b/1", route="/api/b/{id}", error_type="KeyError")

    summary = summarize_error_log_groups(window_hours=24)

    assert summary["window_hours"] == 24
    assert len(summary["groups"]) == 2

    by_route = {group["route_template"]: group for group in summary["groups"]}
    assert by_route["/api/a/{id}"]["count"] == 2
    assert set(by_route["/api/a/{id}"]["ids"]) == {id_a1, id_a2}
    assert by_route["/api/b/{id}"]["count"] == 1
    assert by_route["/api/b/{id}"]["ids"] == [id_b]
    assert by_route["/api/b/{id}"]["error_type"] == "KeyError"


def test_summarize_error_log_groups_caps_representative_ids(clean_error_logs):
    for _ in range(7):
        seed_error_log(path="/api/a/1", route="/api/a/{id}")

    summary = summarize_error_log_groups(window_hours=24, id_limit=3)

    group = summary["groups"][0]
    assert group["count"] == 7
    assert len(group["ids"]) == 3


def test_summarize_error_log_groups_accepts_explicit_session(clean_error_logs):
    seed_error_log(path="/api/a/1", route="/api/a/{id}")

    with get_reusable_sync_transaction() as session:
        summary = summarize_error_log_groups(window_hours=24, session=session)

    assert summary["groups"][0]["count"] == 1
