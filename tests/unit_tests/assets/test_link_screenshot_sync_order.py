"""Order of column writes, job-log rows and commits in LinkScreenshotSyncService.

`sync_screenshot` captures inline. `sync_screenshots` captures a whole batch
first and then persists one outcome per link. Each test records what one of
the two paths does to the link row and the session, in order.
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from fast_domain.assets.models.asset_item import AssetType
from fast_domain.assets.models.asset_item_link import ScreenshotSyncStatus
from fast_domain.assets.services.bounded_parallel import ParallelOutcome
from fast_domain.assets.services.link_screenshot_sync_service import (
    LinkScreenshotSyncService,
)
from fast_domain.egress.proxy import ProxyRequiredError

_SERVICE_MODULE = "fast_domain.assets.services.link_screenshot_sync_service"
_CAPTURED = ParallelOutcome(value=b"png")


class _Link:
    """Link row stand-in that records every write to its columns."""

    def __init__(self, events: list[str], asset_item_id: int = 1, **columns):
        values = {
            "asset_item_id": asset_item_id,
            "url": f"https://example.com/{asset_item_id}",
            "screenshot_storage_path": None,
            "screenshot_synced_at": None,
            "screenshot_sync_status": ScreenshotSyncStatus.NONE,
            "screenshot_attempted_at": None,
            "screenshot_retry_count": 0,
        }
        values.update(columns)
        self.__dict__["_events"] = events
        self.__dict__["_values"] = values
        self.__dict__["_stored"] = dict(values)

    def __getattr__(self, name: str):
        try:
            return self._values[name]
        except KeyError:
            raise AttributeError(name) from None

    def __setattr__(self, name: str, value) -> None:
        self._values[name] = value
        column = name.removeprefix("screenshot_")
        if isinstance(value, datetime):
            written = column
        elif isinstance(value, ScreenshotSyncStatus):
            written = f"{column}={value.value}"
        else:
            written = f"{column}={value}"
        self._events.append(f"link {self.asset_item_id}: {written}")

    def change_unrecorded(self, **columns) -> None:
        """Change columns the way another writer would, without an event."""
        self._values.update(columns)
        self._stored.update(columns)

    def store(self) -> None:
        """Keep the current columns as the stored row."""
        self._stored.clear()
        self._stored.update(self._values)

    def reload(self) -> None:
        """Put the columns back to the stored row, without an event."""
        self._values.clear()
        self._values.update(self._stored)


class _Session:
    """Session stand-in that records commits, rollbacks and added job-log rows.

    Like a real session, a commit stores the tracked links and the job-log
    rows added so far, and a rollback puts the links back to their stored
    rows and drops the job-log rows added since the last commit.
    """

    def __init__(self, events: list[str], *, failing_commit: int | None = None):
        self.job_logs = []
        self._events = events
        self._commits = 0
        self._failing_commit = failing_commit
        self._links: list[_Link] = []
        self._stored_job_logs = 0

    def track(self, link: _Link) -> None:
        self._links.append(link)

    def commit(self) -> None:
        self._commits += 1
        if self._commits == self._failing_commit:
            self._events.append("commit fails")
            raise RuntimeError("commit failed")
        for link in self._links:
            link.store()
        self._stored_job_logs = len(self.job_logs)
        self._events.append("commit")

    def rollback(self) -> None:
        for link in self._links:
            link.reload()
        del self.job_logs[self._stored_job_logs :]
        self._events.append("rollback")

    def add(self, job_log) -> None:
        self.job_logs.append(job_log)
        detail = f" {job_log.detail}" if job_log.detail else ""
        self._events.append(
            f"job log {job_log.asset_item_id}: {job_log.kind} {job_log.status}"
            f" from {job_log.source}{detail}"
        )


class _CaptureClient:
    """Capture client stand-in with programmed results."""

    def __init__(self, events: list[str], *, single, batch, during_batch):
        self._events = events
        self._single = single
        self._batch = batch
        self._during_batch = during_batch

    def capture(self, url, *, browser=None):
        self._events.append(f"capture {url}")
        if isinstance(self._single, Exception):
            raise self._single
        return self._single

    def capture_parallel(self, inputs, *, parallelism):
        asset_ids = ",".join(str(item.asset_id) for item in inputs)
        self._events.append(f"capture batch {asset_ids}")
        if self._during_batch is not None:
            self._during_batch()
        if isinstance(self._batch, Exception):
            raise self._batch
        return list(self._batch)


@pytest.fixture
def events(monkeypatch: pytest.MonkeyPatch):
    """Shared event list; screenshots enabled, error logs recorded as events."""
    recorded: list[str] = []

    class _Handler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            recorded.append(f"log {record.levelname}: {record.getMessage()}")

    monkeypatch.setattr(
        f"{_SERVICE_MODULE}.fast_domain_config.assets.screenshot_enabled", True
    )
    monkeypatch.setattr(
        f"{_SERVICE_MODULE}.fast_domain_config.assets.screenshot_parallelism", 2
    )
    handler = _Handler()
    logger = logging.getLogger(_SERVICE_MODULE)
    logger.addHandler(handler)
    yield recorded
    logger.removeHandler(handler)


def _service(
    events: list[str],
    *,
    session: _Session | None = None,
    single=b"png",
    batch=(),
    during_batch=None,
    save_error: Exception | None = None,
) -> LinkScreenshotSyncService:
    service = LinkScreenshotSyncService(
        session=session or _Session(events),
        upload_root=Path("unused"),
        capture_client=_CaptureClient(
            events, single=single, batch=batch, during_batch=during_batch
        ),
    )

    def save(link, image_bytes):
        events.append(f"save {link.asset_item_id}")
        if save_error is not None:
            raise save_error
        return f"stored/{link.asset_item_id}.png"

    service._save_screenshot = save
    return service


def _sync_inline(service: LinkScreenshotSyncService, link: _Link, **kwargs):
    asset = SimpleNamespace(type=AssetType.LINK, link=link)
    service.asset_repo = SimpleNamespace(get_by_id=lambda asset_id, options=None: asset)
    service.session.track(link)
    result = service.sync_screenshot(link.asset_item_id, **kwargs)
    return (result.asset_id, result.status, result.message)


def _sync_batch(service: LinkScreenshotSyncService, links: list[_Link], **kwargs):
    service._query_by_asset_ids = lambda asset_ids: links
    for link in links:
        service.session.track(link)
    results = service.sync_screenshots(
        asset_ids=[link.asset_item_id for link in links], **kwargs
    )
    return [(result.asset_id, result.status, result.message) for result in results]


def _started(asset_id: int) -> list[str]:
    return [f"link {asset_id}: attempted_at", "commit"]


def _failure_writes(
    asset_id: int, error: str, *, source: str = "manual", retry_count: int = 1
) -> list[str]:
    detail = {"error": error, "retry_count": retry_count}
    return [
        f"link {asset_id}: sync_status=failed",
        f"link {asset_id}: attempted_at",
        f"link {asset_id}: retry_count={retry_count}",
        f"job log {asset_id}: link_screenshot_sync failed from {source} {detail}",
    ]


def _failed(asset_id: int, error: str, **kwargs) -> list[str]:
    return [*_failure_writes(asset_id, error, **kwargs), "commit"]


def _failed_after_error(asset_id: int, error: str, **kwargs) -> list[str]:
    return [
        "rollback",
        f"log ERROR: Screenshot sync failed for asset {asset_id}: {error}",
        *_failed(asset_id, error, **kwargs),
    ]


def _synced(asset_id: int, *, source: str = "manual") -> list[str]:
    return [
        f"save {asset_id}",
        f"link {asset_id}: storage_path=stored/{asset_id}.png",
        f"link {asset_id}: synced_at",
        f"link {asset_id}: sync_status=synced",
        f"link {asset_id}: attempted_at",
        f"link {asset_id}: retry_count=0",
        f"job log {asset_id}: link_screenshot_sync succeeded from {source}",
        "commit",
    ]


class TestInlineSync:
    def test_manual_screenshot_is_skipped_without_any_write(self, events):
        link = _Link(events, screenshot_sync_status=ScreenshotSyncStatus.MANUAL)

        assert _sync_inline(_service(events), link) == (1, "skipped_manual", "")
        assert events == []

    def test_disabled_screenshots_are_skipped_without_any_write(
        self, events, monkeypatch
    ):
        monkeypatch.setattr(
            f"{_SERVICE_MODULE}.fast_domain_config.assets.screenshot_enabled", False
        )
        link = _Link(events, url="")

        assert _sync_inline(_service(events), link) == (1, "skipped_disabled", "")
        assert events == []

    def test_forced_sync_replaces_a_manual_screenshot(self, events):
        link = _Link(events, screenshot_sync_status=ScreenshotSyncStatus.MANUAL)

        assert _sync_inline(_service(events), link, force=True) == (1, "synced", "")
        assert events == [
            *_started(1),
            "capture https://example.com/1",
            *_synced(1),
        ]

    def test_link_without_url_fails_before_any_capture(self, events):
        link = _Link(events, url="")

        result = _sync_inline(_service(events), link, source="cron")

        assert result == (1, "failed", "No URL")
        assert events == _failed(1, "No URL", source="cron")

    def test_capture_without_image_is_recorded_as_a_failure(self, events):
        link = _Link(events)

        result = _sync_inline(_service(events, single=None), link, source="cron")

        assert result == (1, "failed", "Screenshot capture failed")
        assert events == [
            *_started(1),
            "capture https://example.com/1",
            *_failed(1, "Screenshot capture failed", source="cron"),
        ]

    def test_capture_error_is_rolled_back_and_recorded_as_a_failure(self, events):
        link = _Link(events, screenshot_retry_count=2)
        service = _service(events, single=ValueError("blocked"))

        result = _sync_inline(service, link, source="cron")

        assert result == (1, "failed", "blocked")
        assert events == [
            *_started(1),
            "capture https://example.com/1",
            *_failed_after_error(1, "blocked", source="cron", retry_count=3),
        ]

    def test_missing_proxy_stops_the_sync_without_a_failure_record(self, events):
        link = _Link(events)
        service = _service(events, single=ProxyRequiredError("proxy needed"))

        with pytest.raises(ProxyRequiredError, match="proxy needed"):
            _sync_inline(service, link)

        assert events == [*_started(1), "capture https://example.com/1"]
        assert link.screenshot_sync_status == ScreenshotSyncStatus.NONE
        assert link.screenshot_retry_count == 0

    def test_captured_image_is_saved_then_marked_synced(self, events):
        link = _Link(
            events,
            screenshot_sync_status=ScreenshotSyncStatus.FAILED,
            screenshot_retry_count=3,
        )
        session = _Session(events)

        result = _sync_inline(_service(events, session=session), link, source="cron")

        assert result == (1, "synced", "")
        assert events == [
            *_started(1),
            "capture https://example.com/1",
            *_synced(1, source="cron"),
        ]
        (job_log,) = session.job_logs
        # How it works today, not a requirement: the retry reset rewrites
        # attempted_at after synced_at is taken, so started_at is the later one.
        assert job_log.started_at == link.screenshot_attempted_at
        assert job_log.finished_at == link.screenshot_synced_at
        assert job_log.detail == {}

    def test_save_error_is_rolled_back_and_recorded_as_a_failure(self, events):
        link = _Link(events)
        service = _service(events, save_error=OSError("disk full"))

        assert _sync_inline(service, link) == (1, "failed", "disk full")
        assert events == [
            *_started(1),
            "capture https://example.com/1",
            "save 1",
            *_failed_after_error(1, "disk full"),
        ]

    def test_error_while_recording_a_missing_url_stops_the_sync(self, events):
        link = _Link(events, url="")
        session = _Session(events, failing_commit=1)

        # How it works today, not a requirement: an error while this failure
        # is stored is not recorded as another failure.
        with pytest.raises(RuntimeError, match="commit failed"):
            _sync_inline(_service(events, session=session), link)

        assert events == [*_failure_writes(1, "No URL"), "commit fails"]

    def test_error_while_marking_the_start_is_recorded_as_a_failure(self, events):
        link = _Link(events)
        session = _Session(events, failing_commit=1)

        # How it works today, not a requirement: the inline path records this
        # error as a failed sync, while the batch path lets it propagate.
        result = _sync_inline(_service(events, session=session), link)

        assert result == (1, "failed", "commit failed")
        assert events == [
            "link 1: attempted_at",
            "commit fails",
            *_failed_after_error(1, "commit failed"),
        ]

    def test_error_while_recording_a_capture_without_image_is_recorded_too(
        self, events
    ):
        link = _Link(events)
        session = _Session(events, failing_commit=2)

        # How it works today, not a requirement: the inline path records this
        # error as a failed sync, while the batch path lets it propagate.
        result = _sync_inline(_service(events, session=session, single=None), link)

        assert result == (1, "failed", "commit failed")
        assert events == [
            *_started(1),
            "capture https://example.com/1",
            *_failure_writes(1, "Screenshot capture failed"),
            "commit fails",
            *_failed_after_error(1, "commit failed"),
        ]
        # The rollback discards the first failure, so one failure is stored.
        assert link.screenshot_retry_count == 1
        assert [job_log.detail for job_log in session.job_logs] == [
            {"error": "commit failed", "retry_count": 1}
        ]


class TestBatchSync:
    def test_every_link_is_marked_started_before_the_batch_capture(self, events):
        links = [_Link(events, 1), _Link(events, 2)]
        service = _service(events, batch=[_CAPTURED, _CAPTURED])

        results = _sync_batch(service, links, source="cron")

        assert results == [(1, "synced", ""), (2, "synced", "")]
        assert events == [
            *_started(1),
            *_started(2),
            "capture batch 1,2",
            *_synced(1, source="cron"),
            *_synced(2, source="cron"),
        ]

    def test_each_capture_outcome_is_persisted_in_link_order(self, events):
        links = [_Link(events, 1), _Link(events, 2), _Link(events, 3)]
        session = _Session(events)
        service = _service(
            events,
            session=session,
            batch=[
                ParallelOutcome(error=ValueError("blocked")),
                ParallelOutcome(value=None),
                _CAPTURED,
            ],
        )

        results = _sync_batch(service, links, source="cron")

        assert results == [
            (1, "failed", "blocked"),
            (2, "failed", "Screenshot capture failed"),
            (3, "synced", ""),
        ]
        assert events == [
            *_started(1),
            *_started(2),
            *_started(3),
            "capture batch 1,2,3",
            *_failed_after_error(1, "blocked", source="cron"),
            *_failed(2, "Screenshot capture failed", source="cron"),
            *_synced(3, source="cron"),
        ]
        failed_job_log = session.job_logs[0]
        assert failed_job_log.started_at == links[0].screenshot_attempted_at
        assert failed_job_log.finished_at == links[0].screenshot_attempted_at

    def test_links_that_need_no_capture_stay_out_of_the_batch(self, events):
        links = [
            _Link(events, 1, screenshot_sync_status=ScreenshotSyncStatus.MANUAL),
            _Link(events, 2, url=""),
            _Link(events, 3),
        ]
        service = _service(events, batch=[_CAPTURED])

        results = _sync_batch(service, links)

        assert results == [
            (1, "skipped_manual", ""),
            (2, "failed", "No URL"),
            (3, "synced", ""),
        ]
        assert events == [
            *_started(3),
            "capture batch 3",
            *_failed(2, "No URL"),
            *_synced(3),
        ]

    def test_batch_without_capture_targets_does_not_capture(self, events):
        links = [
            _Link(events, 1, screenshot_sync_status=ScreenshotSyncStatus.MANUAL),
            _Link(events, 2, url=""),
        ]

        results = _sync_batch(_service(events), links)

        assert results == [(1, "skipped_manual", ""), (2, "failed", "No URL")]
        assert events == _failed(2, "No URL")

    def test_missing_proxy_stops_the_batch_without_a_failure_record(self, events):
        links = [_Link(events, 1), _Link(events, 2)]
        service = _service(events, batch=ProxyRequiredError("proxy needed"))

        with pytest.raises(ProxyRequiredError, match="proxy needed"):
            _sync_batch(service, links)

        assert events == [*_started(1), *_started(2), "capture batch 1,2"]
        assert [link.screenshot_retry_count for link in links] == [0, 0]

    def test_missing_proxy_while_storing_stops_the_batch(self, events):
        links = [_Link(events, 1), _Link(events, 2)]
        service = _service(
            events,
            batch=[_CAPTURED, _CAPTURED],
            save_error=ProxyRequiredError("proxy needed"),
        )

        with pytest.raises(ProxyRequiredError, match="proxy needed"):
            _sync_batch(service, links)

        assert events == [*_started(1), *_started(2), "capture batch 1,2", "save 1"]
        assert [link.screenshot_retry_count for link in links] == [0, 0]

    def test_save_error_fails_one_link_and_the_batch_continues(self, events):
        links = [_Link(events, 1), _Link(events, 2)]
        service = _service(events, batch=[_CAPTURED, _CAPTURED])
        save = service._save_screenshot

        def save_second_only(link, image_bytes):
            path = save(link, image_bytes)
            if link.asset_item_id == 1:
                raise OSError("disk full")
            return path

        service._save_screenshot = save_second_only

        results = _sync_batch(service, links)

        assert results == [(1, "failed", "disk full"), (2, "synced", "")]
        assert events == [
            *_started(1),
            *_started(2),
            "capture batch 1,2",
            "save 1",
            *_failed_after_error(1, "disk full"),
            *_synced(2),
        ]

    def test_link_state_is_checked_again_after_the_capture(self, events):
        links = [_Link(events, 1), _Link(events, 2), _Link(events, 3)]

        def change_links():
            links[0].change_unrecorded(
                screenshot_sync_status=ScreenshotSyncStatus.MANUAL
            )
            links[1].change_unrecorded(url="")

        service = _service(
            events,
            batch=[_CAPTURED, _CAPTURED, _CAPTURED],
            during_batch=change_links,
        )

        results = _sync_batch(service, links)

        assert results == [
            (1, "skipped_manual", ""),
            (2, "failed", "No URL"),
            (3, "synced", ""),
        ]
        assert events == [
            *_started(1),
            *_started(2),
            *_started(3),
            "capture batch 1,2,3",
            *_failed(2, "No URL"),
            *_synced(3),
        ]

    def test_screenshots_disabled_during_the_capture_are_not_stored(
        self, events, monkeypatch
    ):
        links = [_Link(events, 1), _Link(events, 2)]

        def disable():
            monkeypatch.setattr(
                f"{_SERVICE_MODULE}.fast_domain_config.assets.screenshot_enabled",
                False,
            )

        service = _service(events, batch=[_CAPTURED, _CAPTURED], during_batch=disable)

        results = _sync_batch(service, links)

        assert results == [(1, "skipped_disabled", ""), (2, "skipped_disabled", "")]
        assert events == [*_started(1), *_started(2), "capture batch 1,2"]

    def test_error_while_recording_a_capture_without_image_stops_the_batch(
        self, events
    ):
        links = [_Link(events, 1), _Link(events, 2)]
        service = _service(
            events,
            session=_Session(events, failing_commit=3),
            batch=[ParallelOutcome(value=None), _CAPTURED],
        )

        # How it works today, not a requirement: the batch path lets this error
        # propagate, while the inline path records it as a failed sync.
        with pytest.raises(RuntimeError, match="commit failed"):
            _sync_batch(service, links)

        assert events == [
            *_started(1),
            *_started(2),
            "capture batch 1,2",
            *_failure_writes(1, "Screenshot capture failed"),
            "commit fails",
        ]
