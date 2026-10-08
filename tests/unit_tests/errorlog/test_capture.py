import logging
import queue
import threading
import time
from contextlib import contextmanager
from hashlib import sha256
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import Mock

import repom.database
from sqlalchemy.exc import OperationalError

from fast_domain.errorlog.capture import ErrorLogCapture
from fast_domain.errorlog.config import ErrorLogConfig
from fast_domain.errorlog.models import ErrorLog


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

    assert payload["message"] == text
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


def test_persist_failure_is_logged_once_without_retry_or_ddl(monkeypatch, caplog):
    operational_error = OperationalError(
        "INSERT INTO error_logs", {}, Exception("database is locked")
    )
    insert = Mock(side_effect=operational_error)
    session = SimpleNamespace(add_all=insert)

    @contextmanager
    def transaction():
        yield session

    monkeypatch.setattr(repom.database, "get_reusable_sync_transaction", transaction)
    create_table = Mock()
    monkeypatch.setattr(ErrorLog.__table__, "create", create_table)

    capture = ErrorLogCapture.__new__(ErrorLogCapture)
    capture._stop = threading.Event()
    capture._stop.set()
    capture.queue = queue.Queue()
    capture.queue.put({"source": "internal", "kind": "error"})
    capture.settings = SimpleNamespace(batch_size=10, flush_interval_seconds=0.01)

    with caplog.at_level(logging.ERROR, logger="fast_domain"):
        capture._run()

    failure_records = [
        record
        for record in caplog.records
        if record.getMessage() == "Failed to persist ErrorLog batch"
    ]
    assert len(failure_records) == 1
    assert failure_records[0].exc_info[1] is operational_error
    insert.assert_called_once()
    create_table.assert_not_called()
