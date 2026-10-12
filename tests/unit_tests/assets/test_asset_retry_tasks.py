import inspect
from contextlib import contextmanager

from fast_domain.assets.services.retry_maintenance_service import RetryBacklogCounts
from fast_domain.assets.services.retryable_kinds import RetryableKind
from fast_domain.assets.tasks.assets import (
    abandon_exhausted,
    reinstate_abandoned,
    retry_backlog,
)
from fast_domain.assets.tasks.assets import retry as retry_tasks
from fast_domain.assets.tasks.assets.retry import _parse_retryable_kinds
from fast_domain.invoke.loader import list_tasks_from_packages


def test_retry_tasks_are_registered_under_assets_namespace():
    task_names = {
        name
        for name, _task in list_tasks_from_packages(["fast_domain.assets.tasks"])
    }

    assert {
        "assets.retry-backlog",
        "assets.abandon-exhausted",
        "assets.reinstate-abandoned",
    } <= task_names


def test_abandon_and_reinstate_tasks_default_to_dry_run():
    assert inspect.signature(abandon_exhausted.body).parameters["execute"].default is False
    assert inspect.signature(reinstate_abandoned.body).parameters["execute"].default is False


def test_retry_task_kind_filter_accepts_one_or_many_registered_kinds():
    assert _parse_retryable_kinds("verification") == (RetryableKind.VERIFICATION,)
    assert _parse_retryable_kinds("link_site_check,youtube_download") == (
        RetryableKind.LINK_SITE_CHECK,
        RetryableKind.YOUTUBE_DOWNLOAD,
    )
    assert _parse_retryable_kinds(None) is None


def test_retry_backlog_reports_counts_through_task_summary(monkeypatch, capsys):
    @contextmanager
    def fake_session_context():
        yield object()

    class FakeMaintenanceService:
        def __init__(self, session):
            assert session is not None

        def get_backlog(self, kinds):
            assert kinds == (RetryableKind.VERIFICATION,)
            return {
                RetryableKind.VERIFICATION: RetryBacklogCounts(
                    retrying=2,
                    exhausted=1,
                    abandoned=3,
                )
            }

    monkeypatch.setattr(
        retry_tasks,
        "get_reusable_sync_transaction",
        fake_session_context,
    )
    monkeypatch.setattr(
        retry_tasks,
        "AssetRetryMaintenanceService",
        FakeMaintenanceService,
    )

    result = retry_backlog.body(None, kind="verification")

    assert result["task"] == "assets.retry-backlog"
    assert result["verification.retrying"] == 2
    assert result["verification.exhausted"] == 1
    assert result["verification.abandoned"] == 3
    assert "[assets.retry-backlog]" in capsys.readouterr().out
