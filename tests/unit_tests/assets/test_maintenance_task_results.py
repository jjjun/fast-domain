"""Results and service calls of the asset maintenance task executors.

An executor opens a session, runs one service method, and turns the returned
result objects into the task result: the counters, their order, and the
serialised items. The services are replaced by stubs that return every status
the real service can return, and statuses that no counter knows.
"""

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Callable

import pytest

from fast_domain.assets.services.asset_verification_service import (
    AssetVerificationResult,
)
from fast_domain.assets.services.link_screenshot_sync_service import (
    ScreenshotSyncResult,
)
from fast_domain.assets.services.link_site_check_service import SiteCheckResult
from fast_domain.assets.services.youtube_download_service import (
    YoutubeDownloadDeleteResult,
    YoutubeDownloadResult,
)
from fast_domain.assets.services.youtube_thumbnail_sync_service import (
    ThumbnailSyncResult,
)
from fast_domain.assets.tasks.assets import link, verification, youtube

_LINK_SESSION = "fast_domain.assets.tasks.assets.link.get_reusable_sync_session"
_YOUTUBE_SESSION = "fast_domain.assets.tasks.assets.youtube.get_reusable_sync_session"
_VERIFICATION_TRANSACTION = (
    "fast_domain.assets.tasks.assets.verification.get_reusable_sync_transaction"
)
_SITE_CHECK_SERVICE = (
    "fast_domain.assets.services.link_site_check_service.LinkSiteCheckService"
)
_SCREENSHOT_SERVICE = (
    "fast_domain.assets.services.link_screenshot_sync_service.LinkScreenshotSyncService"
)
_THUMBNAIL_SERVICE = (
    "fast_domain.assets.services.youtube_thumbnail_sync_service."
    "YoutubeThumbnailSyncService"
)
_DOWNLOAD_SERVICE = (
    "fast_domain.assets.services.youtube_download_service.YoutubeDownloadService"
)
_VERIFICATION_SERVICE = (
    "fast_domain.assets.tasks.assets.verification.AssetVerificationService"
)


def _results(build: Callable[[int, str], Any], statuses: dict[str, int]) -> list:
    """`statuses[status]` results per status, each with its own asset id."""
    items: list = []
    for status, count in statuses.items():
        for _ in range(count):
            items.append(build(len(items) + 1, status))
    return items


# Each service result below lists first the statuses the service returns, then
# statuses that the executor of that service has no counter for.
_SITE_CHECK_RESULTS = _results(
    lambda asset_id, status: SiteCheckResult(
        asset_id,
        status,
        http_status=200 + asset_id,
        message=f"site {asset_id}",
    ),
    {
        "ok": 3,
        "redirect": 2,
        "error": 1,
        "timeout": 6,
        "not_found": 4,
        "skipped_deleted": 2,
        "unknown": 1,
        "paused": 1,
    },
)
_SITE_CHECK_FIELDS = ("asset_id", "status", "http_status", "message")

_SCREENSHOT_RESULTS = _results(
    lambda asset_id, status: ScreenshotSyncResult(
        asset_id, status, f"screenshot {asset_id}"
    ),
    {
        "synced": 3,
        "failed": 2,
        "skipped_manual": 1,
        "skipped_disabled": 4,
        "not_found": 2,
        "skipped_deleted": 5,
        "skipped_processing": 1,
        "paused": 1,
    },
)

_THUMBNAIL_RESULTS = _results(
    lambda asset_id, status: ThumbnailSyncResult(
        asset_id, status, f"thumbnail {asset_id}"
    ),
    {
        "synced": 3,
        "failed": 2,
        "skipped_manual": 1,
        "not_found": 4,
        "skipped_deleted": 6,
        "skipped_disabled": 1,
        "paused": 1,
    },
)

_DOWNLOAD_RESULTS = _results(
    lambda asset_id, status: YoutubeDownloadResult(
        asset_id, status, f"download {asset_id}"
    ),
    {
        "downloaded": 3,
        "failed": 2,
        "skipped_not_requested": 1,
        "skipped_manual": 2,
        "skipped_disabled": 1,
        "skipped_processing": 3,
        "not_found": 1,
        "skipped_deleted": 4,
        "skipped_queued": 1,
        "paused": 1,
    },
)
_STATUS_MESSAGE_FIELDS = ("asset_id", "status", "message")

# The delete service does not return "failed"; the executor counts it anyway.
_DELETE_RESULTS = _results(
    lambda asset_id, status: YoutubeDownloadDeleteResult(
        asset_id,
        status,
        f"delete {asset_id}",
        file_deleted=asset_id % 2 == 0,
    ),
    {
        "deleted": 3,
        "failed_file_delete": 2,
        "skipped_processing": 1,
        "skipped_queued": 2,
        "skipped_manual": 1,
        "not_found": 4,
        "failed": 5,
        "skipped_deleted": 1,
        "skipped_disabled": 1,
    },
)
_DELETE_FIELDS = ("asset_id", "status", "message", "file_deleted")

_VERIFICATION_RESULTS = _results(
    lambda asset_id, status: AssetVerificationResult(
        asset_id=asset_id,
        status=status,
        source="stub",
        updated_fields=["duration_ms"],
        verified_metadata={"duration_ms": asset_id},
        diff_metadata={"duration_ms": [0, asset_id]},
        error=f"error {asset_id}",
    ),
    {
        "verified": 3,
        "mismatch": 2,
        "verification_failed": 4,
        "skipped_not_supported": 1,
        "pending": 1,
        "not_required": 1,
    },
)
_VERIFICATION_FIELDS = (
    "asset_id",
    "status",
    "source",
    "updated_fields",
    "verified_metadata",
    "diff_metadata",
    "error",
)

_SELECTOR_CALL = {
    "source": "api",
    "max_retries": 2,
    "retry_after_days": 3,
    "force": True,
    "limit": 7,
    "asset_ids": [4, 9],
    "mode": "stale",
}
_SELECTOR_ARGUMENTS = [
    ("mode", "stale"),
    ("asset_ids", [4, 9]),
    ("limit", 7),
    ("force", True),
    ("retry_after_days", 3),
    ("max_retries", 2),
    ("source", "api"),
]
_SELECTOR_DEFAULT_ARGUMENTS = [
    ("mode", "new"),
    ("asset_ids", None),
    ("limit", None),
    ("force", False),
    ("retry_after_days", None),
    ("max_retries", None),
    ("source", "cron"),
]
_BALANCED_CALL = {"source": "api", "force": True, "limit": 5}
_BALANCED_ARGUMENTS = [("limit", 5), ("force", True), ("source", "api")]
_BALANCED_DEFAULT_ARGUMENTS = [("limit", 5), ("force", False), ("source", "cron")]


@dataclass(frozen=True)
class _Case:
    executor: Callable[..., dict]
    session_scope: str
    service: str
    method: str
    arguments: list[tuple[str, Any]]
    service_results: list
    expected: dict[str, Any]
    fields: tuple[str, ...]
    args: tuple = ()
    kwargs: dict[str, Any] | None = None


def _site_check_cases():
    job = {
        "session_scope": _LINK_SESSION,
        "service": _SITE_CHECK_SERVICE,
        "service_results": _SITE_CHECK_RESULTS,
        "fields": _SITE_CHECK_FIELDS,
    }
    counts = {
        "ok_count": 3,
        "redirect_count": 2,
        "error_count": 7,
        "skipped_count": 4,
    }
    balanced = {
        "mode": "balanced",
        "processed_count": 5,
        "failed_count": 7,
        "skipped_count": 4,
        "ok_count": 3,
        "redirect_count": 2,
    }
    return [
        pytest.param(
            _Case(
                executor=link._execute_check_link_sites,
                method="check_sites",
                kwargs=_SELECTOR_CALL,
                arguments=_SELECTOR_ARGUMENTS,
                expected={"mode": "stale", **counts},
                **job,
            ),
            id="link-site-check",
        ),
        pytest.param(
            _Case(
                executor=link._execute_check_link_sites,
                method="check_sites",
                arguments=_SELECTOR_DEFAULT_ARGUMENTS,
                expected={"mode": "new", **counts},
                **job,
            ),
            id="link-site-check-defaults",
        ),
        pytest.param(
            _Case(
                executor=link._execute_check_link_sites_balanced,
                method="check_sites_balanced",
                kwargs=_BALANCED_CALL,
                arguments=_BALANCED_ARGUMENTS,
                expected=balanced,
                **job,
            ),
            id="link-site-check-balanced",
        ),
        pytest.param(
            _Case(
                executor=link._execute_check_link_sites_balanced,
                method="check_sites_balanced",
                kwargs={"limit": 5},
                arguments=_BALANCED_DEFAULT_ARGUMENTS,
                expected=balanced,
                **job,
            ),
            id="link-site-check-balanced-defaults",
        ),
    ]


def _sync_cases(
    *,
    name: str,
    executor: Callable[..., dict],
    balanced_executor: Callable[..., dict],
    session_scope: str,
    service: str,
    method: str,
    service_results: list,
    skipped_count: int,
):
    job = {
        "session_scope": session_scope,
        "service": service,
        "service_results": service_results,
        "fields": _STATUS_MESSAGE_FIELDS,
    }
    counts = {"synced_count": 3, "failed_count": 2, "skipped_count": skipped_count}
    balanced = {
        "mode": "balanced",
        "processed_count": 3,
        "failed_count": 2,
        "skipped_count": skipped_count,
    }
    return [
        pytest.param(
            _Case(
                executor=executor,
                method=method,
                kwargs=_SELECTOR_CALL,
                arguments=_SELECTOR_ARGUMENTS,
                expected={"mode": "stale", **counts},
                **job,
            ),
            id=name,
        ),
        pytest.param(
            _Case(
                executor=executor,
                method=method,
                arguments=_SELECTOR_DEFAULT_ARGUMENTS,
                expected={"mode": "new", **counts},
                **job,
            ),
            id=f"{name}-defaults",
        ),
        pytest.param(
            _Case(
                executor=balanced_executor,
                method=f"{method}_balanced",
                kwargs=_BALANCED_CALL,
                arguments=_BALANCED_ARGUMENTS,
                expected=balanced,
                **job,
            ),
            id=f"{name}-balanced",
        ),
        pytest.param(
            _Case(
                executor=balanced_executor,
                method=f"{method}_balanced",
                kwargs={"limit": 5},
                arguments=_BALANCED_DEFAULT_ARGUMENTS,
                expected=balanced,
                **job,
            ),
            id=f"{name}-balanced-defaults",
        ),
    ]


def _download_cases():
    job = {
        "session_scope": _YOUTUBE_SESSION,
        "service": _DOWNLOAD_SERVICE,
    }
    download_counts = {"downloaded_count": 3, "failed_count": 2, "skipped_count": 8}
    return [
        pytest.param(
            _Case(
                executor=youtube._execute_download_youtube_assets,
                method="download_assets",
                kwargs=_SELECTOR_CALL,
                arguments=_SELECTOR_ARGUMENTS,
                service_results=_DOWNLOAD_RESULTS,
                expected={"mode": "stale", **download_counts},
                fields=_STATUS_MESSAGE_FIELDS,
                **job,
            ),
            id="youtube-download",
        ),
        pytest.param(
            _Case(
                executor=youtube._execute_download_youtube_assets,
                method="download_assets",
                arguments=_SELECTOR_DEFAULT_ARGUMENTS,
                service_results=_DOWNLOAD_RESULTS,
                expected={"mode": "new", **download_counts},
                fields=_STATUS_MESSAGE_FIELDS,
                **job,
            ),
            id="youtube-download-defaults",
        ),
        pytest.param(
            _Case(
                executor=youtube._execute_delete_youtube_downloads,
                method="delete_downloads",
                kwargs={"asset_ids": [4, 9]},
                arguments=[("asset_ids", [4, 9])],
                service_results=_DELETE_RESULTS,
                expected={
                    "mode": "asset_ids",
                    "deleted_count": 3,
                    "failed_count": 7,
                    "skipped_count": 8,
                },
                fields=_DELETE_FIELDS,
                **job,
            ),
            id="youtube-delete-downloads",
        ),
    ]


def _verification_cases():
    job = {
        "session_scope": _VERIFICATION_TRANSACTION,
        "service": _VERIFICATION_SERVICE,
        "service_results": _VERIFICATION_RESULTS,
        "fields": _VERIFICATION_FIELDS,
    }
    return [
        pytest.param(
            _Case(
                executor=verification._execute_verify_assets,
                method="verify_assets",
                args=([3, 4],),
                kwargs={
                    "force": True,
                    "max_retries": 2,
                    "retry_after_days": 3,
                    "source": "manual",
                    "mode": "failed",
                    "limit": 5,
                },
                arguments=[
                    ("asset_ids", [3, 4]),
                    ("limit", 5),
                    ("mode", "failed"),
                    ("source", "manual"),
                    ("retry_after_days", 3),
                    ("max_retries", 2),
                    ("force", True),
                ],
                expected={
                    "requested_ids": [3, 4],
                    "mode": "failed",
                    "verified_count": 5,
                    "failed_count": 4,
                },
                **job,
            ),
            id="asset-verification",
        ),
        pytest.param(
            _Case(
                executor=verification._execute_verify_assets,
                method="verify_assets",
                arguments=[
                    ("asset_ids", None),
                    ("limit", None),
                    ("mode", "new"),
                    ("source", "scheduled"),
                    ("retry_after_days", None),
                    ("max_retries", None),
                    ("force", False),
                ],
                expected={
                    "requested_ids": [],
                    "mode": "new",
                    "verified_count": 5,
                    "failed_count": 4,
                },
                **job,
            ),
            id="asset-verification-defaults",
        ),
        pytest.param(
            _Case(
                executor=verification._execute_verify_assets_balanced,
                method="verify_assets_balanced",
                kwargs={"source": "manual", "limit": 5},
                arguments=[("limit", 5), ("source", "manual")],
                expected={
                    "requested_ids": [],
                    "mode": "balanced",
                    "processed_count": 5,
                    "failed_count": 4,
                },
                **job,
            ),
            id="asset-verification-balanced",
        ),
        pytest.param(
            _Case(
                executor=verification._execute_verify_assets_balanced,
                method="verify_assets_balanced",
                kwargs={"limit": 5},
                arguments=[("limit", 5), ("source", "scheduled")],
                expected={
                    "requested_ids": [],
                    "mode": "balanced",
                    "processed_count": 5,
                    "failed_count": 4,
                },
                **job,
            ),
            id="asset-verification-balanced-defaults",
        ),
    ]


_CASES = [
    *_site_check_cases(),
    *_sync_cases(
        name="link-screenshot",
        executor=link._execute_sync_link_screenshots,
        balanced_executor=link._execute_sync_link_screenshots_balanced,
        session_scope=_LINK_SESSION,
        service=_SCREENSHOT_SERVICE,
        method="sync_screenshots",
        service_results=_SCREENSHOT_RESULTS,
        skipped_count=7,
    ),
    *_sync_cases(
        name="youtube-thumbnail",
        executor=youtube._execute_sync_youtube_thumbnails,
        balanced_executor=youtube._execute_sync_youtube_thumbnails_balanced,
        session_scope=_YOUTUBE_SESSION,
        service=_THUMBNAIL_SERVICE,
        method="sync_thumbnails",
        service_results=_THUMBNAIL_RESULTS,
        skipped_count=5,
    ),
    *_download_cases(),
    *_verification_cases(),
]


class _ServiceResults(list):
    """A service result list that records each time it is read."""

    def __init__(self, items, events):
        super().__init__(items)
        self._events = events

    def __iter__(self):
        self._events.append("results read")
        return super().__iter__()


def _stub_service(monkeypatch, case: _Case, *, results=(), error=None):
    """Replace the session scope and the service class of an executor."""
    events: list[Any] = []
    session = object()

    @contextmanager
    def session_scope():
        events.append("scope entered")
        try:
            yield session
        except Exception as exc:
            events.append(("scope failed", exc))
            raise
        events.append("scope left")

    class Service:
        def __init__(self, *args, **kwargs):
            events.append(("service built", args, kwargs))

        def __getattr__(self, name):
            def method(*args, **kwargs):
                events.append(("service called", name, args, list(kwargs.items())))
                if error is not None:
                    raise error
                return _ServiceResults(results, events)

            return method

    monkeypatch.setattr(case.session_scope, session_scope)
    monkeypatch.setattr(case.service, Service)
    return events, session


def _run(case: _Case) -> dict:
    return case.executor(*case.args, **(case.kwargs or {}))


@pytest.mark.parametrize("case", _CASES)
def test_executor_calls_one_service_method_inside_the_session_scope(
    monkeypatch, case
):
    events, session = _stub_service(monkeypatch, case, results=case.service_results)

    _run(case)

    assert events[:4] == [
        "scope entered",
        ("service built", (), {"session": session}),
        ("service called", case.method, (), case.arguments),
        "scope left",
    ]
    # The results are counted and serialised after the session scope is left.
    assert events[4:]
    assert set(events[4:]) == {"results read"}


@pytest.mark.parametrize("case", _CASES)
def test_executor_result_counts_statuses_and_serialises_every_item(
    monkeypatch, case
):
    _stub_service(monkeypatch, case, results=case.service_results)

    result = _run(case)

    assert type(result) is dict
    assert list(result) == [*case.expected, "results"]
    assert result == {
        **case.expected,
        "results": [
            {name: getattr(item, name) for name in case.fields}
            for item in case.service_results
        ],
    }
    assert [list(item) for item in result["results"]] == [
        list(case.fields) for _ in case.service_results
    ]


@pytest.mark.parametrize("case", _CASES)
def test_executor_result_for_an_empty_service_result(monkeypatch, case):
    _stub_service(monkeypatch, case, results=[])

    result = _run(case)

    expected = {
        key: 0 if key.endswith("_count") else value
        for key, value in case.expected.items()
    }
    assert list(result) == [*expected, "results"]
    assert result == {**expected, "results": []}


@pytest.mark.parametrize("case", _CASES)
def test_executor_lets_a_service_error_pass_through_the_session_scope(
    monkeypatch, case
):
    error = RuntimeError("service failed")
    events, _session = _stub_service(monkeypatch, case, error=error)

    with pytest.raises(RuntimeError) as excinfo:
        _run(case)

    assert excinfo.value is error
    assert events[-1] == ("scope failed", error)
    assert "results read" not in events
