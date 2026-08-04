import time
from types import SimpleNamespace

from fast_domain.errorlog.capture import ErrorLogCapture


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
        capture._dedup[("ExpiredError", "/items/1", None)] = time.monotonic() - 2
        capture.submit({"error_type": "CurrentError", "path": "/items/2"})
    finally:
        capture.stop()

    assert set(capture._dedup) == {("CurrentError", "/items/2", None)}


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
