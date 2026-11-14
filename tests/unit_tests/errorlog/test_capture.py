import logging
import time
from contextlib import contextmanager
from hashlib import sha256
from time import perf_counter
from types import SimpleNamespace

import repom.database
from sqlalchemy.exc import OperationalError

from fast_domain.errorlog.capture import ErrorLogCapture
from fast_domain.errorlog.config import ErrorLogConfig


def test_capture_request_exception_enqueues_sanitized_payload(monkeypatch):
    settings = SimpleNamespace(
        queue_size=10,
        batch_size=10,
        flush_interval_seconds=1,
        dedup_window_seconds=0,
        secret_key_pattern="password|token",
        redact_patterns=[],
        environment_secret_keys=[],
    )
    monkeypatch.setattr(ErrorLogCapture, "_run", lambda self: self._stop.wait())
    capture = ErrorLogCapture(settings)
    try:
        try:
            raise RuntimeError("password=plain")
        except RuntimeError as exc:
            capture.capture_request_exception(
                {"method": "GET", "path": "/private", "route": None},
                "request-id",
                exc,
            )
        payload = capture.queue.get_nowait()
    finally:
        capture.stop()

    assert payload["source"] == "request"
    assert payload["request_id"] == "request-id"
    assert payload["message"] == "password=[REDACTED]"
    assert "plain" not in payload["traceback"]


def test_capture_truncates_method_path_and_message_before_enqueue(monkeypatch):
    monkeypatch.setattr(ErrorLogCapture, "_run", lambda self: self._stop.wait())
    capture = ErrorLogCapture(ErrorLogConfig())
    try:
        payload = capture._payload(
            source="request",
            kind="exception",
            method="GET" * 10,
            path="/" + "p" * 5000,
            status_code=500,
            error_type="RuntimeError",
            message="x" * 100000,
            tb=None,
            request_id="request-id",
        )
        capture.submit(payload)
        queued = capture.queue.get_nowait()
    finally:
        capture.stop()

    assert len(queued["method"]) == 16
    assert queued["method"].endswith("...[truncated]")
    assert len(queued["path"]) == 2048
    assert queued["path"].endswith("...[truncated]")
    assert len(queued["message"]) == 8192
    assert queued["message"].endswith("...[truncated]")


def test_capture_uses_configured_max_message_chars(monkeypatch):
    monkeypatch.setattr(ErrorLogCapture, "_run", lambda self: self._stop.wait())
    capture = ErrorLogCapture(ErrorLogConfig(max_message_chars=64))
    try:
        payload = capture._payload(
            source="internal",
            kind="error",
            method=None,
            path=None,
            status_code=None,
            error_type="RuntimeError",
            message="x" * 100,
            tb=None,
            request_id=None,
        )
    finally:
        capture.stop()

    assert len(payload["message"]) == 64
    assert payload["message"].endswith("...[truncated]")


def test_capture_request_exception_redacts_quoted_json_credentials(monkeypatch):
    settings = SimpleNamespace(
        queue_size=10,
        batch_size=10,
        flush_interval_seconds=1,
        dedup_window_seconds=0,
        secret_key_pattern="password|token",
        redact_patterns=[],
        environment_secret_keys=[],
    )
    monkeypatch.setattr(ErrorLogCapture, "_run", lambda self: self._stop.wait())
    capture = ErrorLogCapture(settings)
    try:
        try:
            raise RuntimeError('{"password": "exception-secret"}')
        except RuntimeError as exc:
            capture.capture_request_exception(
                {"method": "GET", "path": "/private", "route": None},
                "request-id",
                exc,
            )
        payload = capture.queue.get_nowait()
    finally:
        capture.stop()

    assert payload["message"] == '{"password": "[REDACTED]"}'
    assert "exception-secret" not in payload["traceback"]


def test_capture_payload_building_handles_repeated_incomplete_secret_prefixes(monkeypatch):
    monkeypatch.setattr(ErrorLogCapture, "_run", lambda self: self._stop.wait())
    capture = ErrorLogCapture(ErrorLogConfig())
    text = "x-" * (256 * 1024 // 2)

    try:
        started = perf_counter()
        payload = capture._payload(
            source="internal",
            kind="error",
            method=None,
            path=None,
            status_code=None,
            error_type="RuntimeError",
            message=text,
            tb=None,
            request_id=None,
        )
        elapsed = perf_counter() - started
    finally:
        capture.stop()

    assert len(payload["message"]) == 8192
    assert payload["message"].endswith("...[truncated]")
    assert elapsed < 2


def test_capture_prunes_expired_dedup_entries(monkeypatch):
    settings = SimpleNamespace(
        queue_size=10,
        batch_size=10,
        flush_interval_seconds=1,
        dedup_window_seconds=1,
        secret_key_pattern="password|token",
        redact_patterns=[],
        environment_secret_keys=[],
    )
    monkeypatch.setattr(ErrorLogCapture, "_run", lambda self: self._stop.wait())
    capture = ErrorLogCapture(settings)
    try:
        capture._dedup[("ExpiredError", "/items/1", None, sha256(b"").hexdigest()[:16])] = time.monotonic() - 2
        capture.submit({"error_type": "CurrentError", "path": "/items/2"})
    finally:
        capture.stop()

    assert set(capture._dedup) == {
        ("CurrentError", "/items/2", None, sha256(b"").hexdigest()[:16])
    }


def test_capture_stop_drains_queued_events(monkeypatch):
    settings = SimpleNamespace(
        queue_size=10,
        batch_size=10,
        flush_interval_seconds=60,
        dedup_window_seconds=0,
        secret_key_pattern="password|token",
        redact_patterns=[],
        environment_secret_keys=[],
    )
    persisted = []
    monkeypatch.setattr(ErrorLogCapture, "_persist", lambda self, batch: persisted.extend(batch))
    capture = ErrorLogCapture(settings)
    capture.submit({"error_type": "CurrentError", "path": "/items/2"})
    capture.stop()

    assert persisted == [{"error_type": "CurrentError", "path": "/items/2"}]


def test_capture_dedup_keeps_different_logger_names(monkeypatch):
    settings = SimpleNamespace(
        queue_size=10,
        batch_size=10,
        flush_interval_seconds=1,
        dedup_window_seconds=60,
        secret_key_pattern="password|token",
        redact_patterns=[],
        environment_secret_keys=[],
    )
    monkeypatch.setattr(ErrorLogCapture, "_run", lambda self: self._stop.wait())
    capture = ErrorLogCapture(settings)
    try:
        capture.submit(
            {"error_type": "RuntimeError", "path": None, "logger_name": "tasks.one"}
        )
        capture.submit(
            {"error_type": "RuntimeError", "path": None, "logger_name": "tasks.two"}
        )
        assert capture.queue.qsize() == 2
    finally:
        capture.stop()


def test_capture_dedup_keeps_different_messages(monkeypatch):
    settings = SimpleNamespace(
        queue_size=10,
        batch_size=10,
        flush_interval_seconds=1,
        dedup_window_seconds=60,
        secret_key_pattern="password|token",
        redact_patterns=[],
        environment_secret_keys=[],
    )
    monkeypatch.setattr(ErrorLogCapture, "_run", lambda self: self._stop.wait())
    capture = ErrorLogCapture(settings)
    try:
        payload = {"error_type": "ERROR", "path": None, "logger_name": "tasks.one"}
        capture.submit({**payload, "message": "first failure"})
        capture.submit({**payload, "message": "second failure"})

        assert capture.queue.qsize() == 2
    finally:
        capture.stop()


def test_capture_dedup_suppresses_same_message(monkeypatch):
    settings = SimpleNamespace(
        queue_size=10,
        batch_size=10,
        flush_interval_seconds=1,
        dedup_window_seconds=60,
        secret_key_pattern="password|token",
        redact_patterns=[],
        environment_secret_keys=[],
    )
    monkeypatch.setattr(ErrorLogCapture, "_run", lambda self: self._stop.wait())
    capture = ErrorLogCapture(settings)
    try:
        payload = {
            "error_type": "ERROR",
            "path": None,
            "logger_name": "tasks.one",
            "message": "repeated failure",
        }
        capture.submit(payload)
        capture.submit(payload)

        assert capture.queue.qsize() == 1
    finally:
        capture.stop()


def test_capture_dedup_does_not_refresh_suppressed_timestamp(monkeypatch):
    settings = SimpleNamespace(
        queue_size=10,
        batch_size=10,
        flush_interval_seconds=1,
        dedup_window_seconds=60,
        secret_key_pattern="password|token",
        redact_patterns=[],
        environment_secret_keys=[],
    )
    monkeypatch.setattr(ErrorLogCapture, "_run", lambda self: self._stop.wait())
    capture = ErrorLogCapture(settings)
    try:
        payload = {
            "error_type": "ERROR",
            "path": None,
            "logger_name": "tasks.one",
            "message": "repeated failure",
        }
        capture.submit(payload)
        key = capture._dedup_key(payload)
        submitted_at = capture._dedup[key]

        capture.submit(payload)

        assert capture._dedup[key] == submitted_at
    finally:
        capture.stop()


def test_capture_dedup_keeps_first_event_when_clock_is_below_window(monkeypatch):
    # time.monotonic() has an arbitrary origin and on Linux counts from boot,
    # so a freshly started host can read below dedup_window_seconds. An unseen
    # key must still be captured instead of being compared against time zero.
    import fast_domain.errorlog.capture as capture_module

    settings = SimpleNamespace(
        queue_size=10,
        batch_size=10,
        flush_interval_seconds=1,
        dedup_window_seconds=60,
        secret_key_pattern="password|token",
        redact_patterns=[],
        environment_secret_keys=[],
    )
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(
        capture_module, "time", SimpleNamespace(monotonic=lambda: clock.now)
    )
    monkeypatch.setattr(ErrorLogCapture, "_run", lambda self: self._stop.wait())
    capture = ErrorLogCapture(settings)
    try:
        payload = {
            "error_type": "ERROR",
            "path": None,
            "logger_name": "tasks.one",
            "message": "failure right after boot",
        }
        capture.submit(payload)
        assert capture.queue.qsize() == 1

        clock.now = 59.0
        capture.submit(payload)
        assert capture.queue.qsize() == 1

        clock.now = 60.0
        capture.submit(payload)
        assert capture.queue.qsize() == 2
    finally:
        capture.stop()


def test_capture_dedup_evicts_oldest_entries_at_size_bound(monkeypatch):
    settings = SimpleNamespace(
        queue_size=10,
        batch_size=10,
        flush_interval_seconds=1,
        dedup_window_seconds=60,
        dedup_max_entries=2,
        secret_key_pattern="password|token",
        redact_patterns=[],
        environment_secret_keys=[],
    )
    monkeypatch.setattr(ErrorLogCapture, "_run", lambda self: self._stop.wait())
    capture = ErrorLogCapture(settings)
    try:
        for message in ("first", "second", "third"):
            capture.submit(
                {
                    "error_type": "ERROR",
                    "path": None,
                    "logger_name": "tasks.one",
                    "message": message,
                }
            )

        assert len(capture._dedup) == 2
        assert capture._dedup_key(
            {"error_type": "ERROR", "path": None, "logger_name": "tasks.one", "message": "first"}
        ) not in capture._dedup
    finally:
        capture.stop()


def test_persist_falls_back_to_individual_records_after_batch_failure(
    monkeypatch, caplog
):
    operational_error = OperationalError(
        "INSERT INTO error_logs", {}, Exception("database is locked")
    )
    persisted_sources = []

    class Session:
        def add_all(self, records):
            list(records)
            raise operational_error

        def add(self, record):
            if record.source == "bad":
                raise ValueError("row constraint failed")
            persisted_sources.append(record.source)

    @contextmanager
    def transaction():
        yield Session()

    monkeypatch.setattr(repom.database, "get_reusable_sync_transaction", transaction)
    capture = ErrorLogCapture.__new__(ErrorLogCapture)

    with caplog.at_level(logging.ERROR, logger="fast_domain"):
        capture._persist(
            [
                {"source": "first", "kind": "error"},
                {"source": "bad", "kind": "error"},
                {"source": "last", "kind": "error"},
            ]
        )

    batch_failure_records = [
        record
        for record in caplog.records
        if record.getMessage() == "Failed to persist ErrorLog batch"
    ]
    row_failure_records = [
        record
        for record in caplog.records
        if record.getMessage() == "Failed to persist ErrorLog record"
    ]
    assert persisted_sources == ["first", "last"]
    assert len(batch_failure_records) == 1
    assert batch_failure_records[0].exc_info[1] is operational_error
    assert len(row_failure_records) == 1
