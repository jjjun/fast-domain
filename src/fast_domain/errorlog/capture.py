"""Best-effort asynchronous capture for structured operational errors."""

from __future__ import annotations

import logging
import queue
import threading
import time
import traceback
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from hashlib import sha256
from typing import Any

from starlette.types import ASGIApp, Receive, Scope, Send

from fast_domain.errorlog.models import ErrorLog
from fast_domain.redaction import redact_sensitive_text, sanitize_traceback

_METHOD_MAX_CHARS = 16
_PATH_MAX_CHARS = 2048
_DEFAULT_MAX_MESSAGE_CHARS = 8192
_TRUNCATION_SUFFIX = "...[truncated]"


def _truncate_text(value: str, max_chars: int) -> str:
    max_chars = max(0, max_chars)
    if len(value) <= max_chars:
        return value
    suffix = _TRUNCATION_SUFFIX[:max_chars]
    return f"{value[:max_chars - len(suffix)]}{suffix}"


class ErrorLogCapture:
    def __init__(self, settings: Any):
        self.settings = settings
        self.queue: queue.Queue[dict[str, Any] | None] = queue.Queue(maxsize=settings.queue_size)
        self._dedup: dict[tuple[Any, ...], float] = {}
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="fast-domain-errorlog", daemon=True)
        self._thread.start()

    def submit(self, payload: dict[str, Any]) -> None:
        if self._stop.is_set():
            return
        key = self._dedup_key(payload)
        now = time.monotonic()
        self._prune_dedup(now)
        # monotonic() has an arbitrary origin (boot time on Linux), so an unseen
        # key must not be compared against zero or early events are dropped.
        last_submitted_at = self._dedup.get(key)
        if (
            last_submitted_at is not None
            and now - last_submitted_at < self.settings.dedup_window_seconds
        ):
            return
        self._dedup[key] = now
        self._prune_dedup(now)
        if getattr(self.settings, "persist_synchronously", False):
            self._persist([payload])
            return
        try:
            self.queue.put_nowait(payload)
        except queue.Full:
            logging.getLogger("fast_domain").warning("ErrorLog queue is full; dropping event", extra={"fast_domain_errorlog": True})

    def _prune_dedup(self, now: float) -> None:
        window = self.settings.dedup_window_seconds
        if window <= 0:
            self._dedup.clear()
            return
        self._dedup = {
            key: submitted_at
            for key, submitted_at in self._dedup.items()
            if now - submitted_at < window
        }
        max_entries = getattr(self.settings, "dedup_max_entries", self.settings.queue_size)
        if max_entries >= 0 and len(self._dedup) > max_entries:
            for _ in range(len(self._dedup) - max_entries):
                del self._dedup[next(iter(self._dedup))]

    def _dedup_key(self, payload: dict[str, Any]) -> tuple[Any, ...]:
        key = (
            payload["error_type"],
            payload.get("path"),
            payload.get("logger_name"),
        )
        if getattr(self.settings, "dedup_key_strategy", "message") == "legacy":
            return key
        message = str(payload.get("message") or "")
        return (*key, sha256(message.encode()).hexdigest()[:16])

    def capture_request_exception(self, scope: Scope, request_id: str, exc: BaseException) -> None:
        self.submit(self._request_payload(scope, request_id, type(exc).__name__, str(exc), traceback.format_exc(), 500))

    def capture_handled_exception(self, request: Any, exc: Exception, status_code: int) -> None:
        if status_code < 500:
            return
        scope = request.scope
        self.submit(self._request_payload(scope, scope.get("fast_domain_request_id"), type(exc).__name__, str(exc), None, status_code))

    def _request_payload(self, scope: Scope, request_id: str | None, error_type: str, message: str, tb: str | None, status_code: int) -> dict[str, Any]:
        return self._payload(source="request", kind="exception", method=scope.get("method"), path=scope.get("path"), status_code=status_code, error_type=error_type, message=message, tb=tb, request_id=request_id, context={"route": getattr(scope.get("route"), "path", None)})

    def capture_log_record(self, record: logging.LogRecord) -> None:
        if getattr(record, "fast_domain_errorlog", False):
            return
        tb = "".join(traceback.format_exception(*record.exc_info)) if record.exc_info else None
        self.submit(self._payload(source="internal", kind=record.levelname.lower(), method=None, path=None, status_code=None, error_type=record.exc_info[0].__name__ if record.exc_info else record.levelname, message=record.getMessage(), tb=tb, request_id=None, logger_name=record.name, context={"module": record.module, "function": record.funcName, "line": record.lineno}))

    def _payload(self, *, source: str, kind: str, method: str | None, path: str | None, status_code: int | None, error_type: str, message: str, tb: str | None, request_id: str | None, logger_name: str | None = None, context: dict[str, Any] | None = None) -> dict[str, Any]:
        options = {"secret_key_pattern": self.settings.secret_key_pattern, "extra_patterns": self.settings.redact_patterns, "environment_secret_keys": self.settings.environment_secret_keys}
        redacted_path = redact_sensitive_text(path or "", **options)
        redacted_message = redact_sensitive_text(message, **options)
        max_message_chars = int(
            getattr(self.settings, "max_message_chars", _DEFAULT_MAX_MESSAGE_CHARS)
        )
        return {
            "source": source,
            "kind": kind,
            "method": _truncate_text(method or "", _METHOD_MAX_CHARS) or None,
            "path": _truncate_text(redacted_path, _PATH_MAX_CHARS) or None,
            "status_code": status_code,
            "error_type": error_type,
            "message": _truncate_text(redacted_message, max_message_chars),
            "traceback": sanitize_traceback(tb, **options) if tb else None,
            "request_id": request_id,
            "logger_name": logger_name,
            "context_json": context,
            "occurred_at": datetime.now(timezone.utc),
        }

    def _run(self) -> None:
        while not self._stop.is_set() or not self.queue.empty():
            batch: list[dict[str, Any]] = []
            try:
                item = self.queue.get(timeout=self.settings.flush_interval_seconds)
                if item is not None:
                    batch.append(item)
                while len(batch) < self.settings.batch_size:
                    item = self.queue.get_nowait()
                    if item is not None:
                        batch.append(item)
            except queue.Empty:
                pass
            if batch:
                try:
                    self._persist(batch)
                except Exception:
                    logging.getLogger("fast_domain").exception("Failed to persist ErrorLog batch", extra={"fast_domain_errorlog": True})

    def _persist(self, batch: list[dict[str, Any]]) -> None:
        from repom.database import get_reusable_sync_transaction

        try:
            with get_reusable_sync_transaction() as session:
                session.add_all(ErrorLog(**item) for item in batch)
        except Exception:
            logging.getLogger("fast_domain").exception(
                "Failed to persist ErrorLog batch",
                extra={"fast_domain_errorlog": True},
            )
            for item in batch:
                try:
                    with get_reusable_sync_transaction() as session:
                        session.add(ErrorLog(**item))
                except Exception:
                    logging.getLogger("fast_domain").exception(
                        "Failed to persist ErrorLog record",
                        extra={"fast_domain_errorlog": True},
                    )

    def stop(self) -> None:
        self._stop.set()
        try:
            self.queue.put_nowait(None)
        except queue.Full:
            pass
        self._thread.join(timeout=2)


def _resolve_capture_logger_prefixes(settings: Any) -> tuple[str, ...]:
    return tuple(getattr(settings, "capture_logger_prefixes", None) or ["fast_domain"])


def _attachment_logger_prefixes(prefixes: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(
        prefix
        for index, prefix in enumerate(prefixes)
        if prefix not in prefixes[:index]
        and not any(prefix != ancestor and prefix.startswith(f"{ancestor}.") for ancestor in prefixes)
    )


class ErrorLogHandler(logging.Handler):
    basekit_configures_output = False

    def __init__(self, capture: ErrorLogCapture, prefixes: tuple[str, ...] | None = None):
        super().__init__(logging.WARNING)
        self.capture = capture
        self.prefixes = prefixes or _resolve_capture_logger_prefixes(capture.settings)

    def emit(self, record: logging.LogRecord) -> None:
        if any(record.name.startswith(prefix) for prefix in self.prefixes):
            self.capture.capture_log_record(record)


class _ErrorLogLoggingState:
    def __init__(self, settings: Any, prefixes: tuple[str, ...]):
        self.capture = ErrorLogCapture(settings)
        self.prefixes = prefixes
        self.handler = ErrorLogHandler(self.capture, prefixes)
        self.loggers: list[logging.Logger] = []
        self.holders = 0
        self.update_loggers()

    def update_loggers(self) -> None:
        attachment_prefixes = _attachment_logger_prefixes(self.prefixes)
        loggers = [logging.getLogger(prefix) for prefix in attachment_prefixes]
        for logger in self.loggers:
            if logger not in loggers:
                logger.removeHandler(self.handler)
        for logger in loggers:
            if logger not in self.loggers:
                logger.addHandler(self.handler)
        self.loggers = loggers


class ErrorLogLogging:
    def __init__(self, state: _ErrorLogLoggingState):
        self._state = state
        self._stopped = False

    @property
    def capture(self) -> ErrorLogCapture:
        return self._state.capture

    @property
    def handler(self) -> ErrorLogHandler:
        return self._state.handler

    @property
    def loggers(self) -> list[logging.Logger]:
        return self._state.loggers

    def stop(self) -> None:
        global _errorlog_logging_state

        if self._stopped:
            return
        self._stopped = True
        self._state.holders -= 1
        if self._state.holders:
            return
        self._state.capture.stop()
        for logger in self._state.loggers:
            logger.removeHandler(self._state.handler)
        _errorlog_logging_state = None


_errorlog_logging_state: _ErrorLogLoggingState | None = None


def install_errorlog_logging(settings: Any) -> ErrorLogLogging:
    """Attach error-log capture to configured logging namespaces."""
    global _errorlog_logging_state

    prefixes = _resolve_capture_logger_prefixes(settings)
    if _errorlog_logging_state is None:
        _errorlog_logging_state = _ErrorLogLoggingState(settings, prefixes)
    else:
        _errorlog_logging_state.prefixes = tuple(
            dict.fromkeys((*_errorlog_logging_state.prefixes, *prefixes))
        )
        _errorlog_logging_state.handler.prefixes = _errorlog_logging_state.prefixes
        _errorlog_logging_state.update_loggers()
    _errorlog_logging_state.holders += 1
    return ErrorLogLogging(_errorlog_logging_state)


@asynccontextmanager
async def errorlog_lifespan(app: Any):
    yield
    logging_capture = getattr(app.state, "errorlog_logging", None)
    if logging_capture is not None:
        logging_capture.stop()


class ErrorLogMiddleware:
    def __init__(self, app: ASGIApp, capture: ErrorLogCapture):
        self.app = app
        self.capture = capture

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = str(uuid.uuid4())
        scope["fast_domain_request_id"] = request_id

        async def send_with_request_id(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                message.setdefault("headers", []).append((b"x-request-id", request_id.encode()))
            await send(message)
        try:
            await self.app(scope, receive, send_with_request_id)
        except Exception as exc:
            self.capture.capture_request_exception(scope, request_id, exc)
            raise


def install_errorlog(app: Any, settings: Any) -> ErrorLogCapture:
    logging_capture = install_errorlog_logging(settings)
    app.add_middleware(ErrorLogMiddleware, capture=logging_capture.capture)
    app.state.errorlog_capture = logging_capture.capture
    app.state.errorlog_handler = logging_capture.handler
    app.state.errorlog_loggers = logging_capture.loggers
    app.state.errorlog_logging = logging_capture
    return logging_capture.capture
