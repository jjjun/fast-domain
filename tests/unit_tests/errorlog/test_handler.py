import asyncio
import logging
from types import SimpleNamespace

import pytest

from fast_domain.errorlog.capture import (
    ErrorLogCapture,
    ErrorLogHandler,
    errorlog_lifespan,
    install_errorlog,
)
from fast_domain.errorlog.config import ErrorLogConfig


def _settings(prefixes=None):
    return SimpleNamespace(
        queue_size=10,
        batch_size=10,
        flush_interval_seconds=1,
        dedup_window_seconds=0,
        secret_key_pattern="password|token",
        redact_patterns=[],
        environment_secret_keys=[],
        capture_logger_prefixes=prefixes,
    )


@pytest.fixture
def capture(monkeypatch):
    monkeypatch.setattr(ErrorLogCapture, "_run", lambda self: self._stop.wait())
    instance = ErrorLogCapture(_settings())
    yield instance
    instance.stop()


def _record(name, *, marked=False):
    record = logging.LogRecord(name, logging.WARNING, __file__, 1, "warning", (), None)
    if marked:
        record.fast_domain_errorlog = True
    return record


async def _teardown(app) -> None:
    async with errorlog_lifespan(app):
        pass


@pytest.fixture
def installed_errorlog(monkeypatch):
    monkeypatch.setattr(ErrorLogCapture, "_run", lambda self: self._stop.wait())
    apps = []

    def install(prefixes):
        app = SimpleNamespace(state=SimpleNamespace(), add_middleware=lambda *args, **kwargs: None)
        capture = install_errorlog(app, _settings(prefixes))
        apps.append(app)
        return app, capture

    yield install

    for app in apps:
        asyncio.run(_teardown(app))


def test_handler_uses_default_prefix_when_prefixes_are_unset(capture):
    assert ErrorLogConfig().capture_logger_prefixes == ["fast_domain"]
    del capture.settings.capture_logger_prefixes
    handler = ErrorLogHandler(capture)

    handler.emit(_record("fast_domain.service"))
    handler.emit(_record("myapp.service"))

    assert capture.queue.get_nowait()["logger_name"] == "fast_domain.service"
    assert capture.queue.empty()


def test_handler_captures_configured_application_prefix(capture):
    capture.settings.capture_logger_prefixes = ["fast_domain", "myapp"]
    handler = ErrorLogHandler(capture)

    handler.emit(_record("myapp.service"))

    payload = capture.queue.get_nowait()
    assert payload["source"] == "internal"
    assert payload["logger_name"] == "myapp.service"


def test_handler_skips_unconfigured_logger_prefix(capture):
    capture.settings.capture_logger_prefixes = ["fast_domain"]
    handler = ErrorLogHandler(capture)

    handler.emit(_record("myapp.service"))

    assert capture.queue.empty()


def test_handler_uses_default_prefix_when_prefixes_are_empty(capture):
    capture.settings.capture_logger_prefixes = []
    handler = ErrorLogHandler(capture)

    handler.emit(_record("myapp.service"))
    handler.emit(_record("fast_domain.service"))

    assert capture.queue.get_nowait()["logger_name"] == "fast_domain.service"
    assert capture.queue.empty()


def test_handler_skips_errorlog_marked_records(capture):
    handler = ErrorLogHandler(capture)

    handler.emit(_record("fast_domain.service", marked=True))

    assert capture.queue.empty()


def test_install_captures_application_logger_and_removes_handlers_on_teardown(installed_errorlog):
    app, capture = installed_errorlog(["fast_domain", "myapp", "myapp.service"])

    logging.getLogger("myapp.service").warning("application error")

    payload = capture.queue.get_nowait()
    assert payload["source"] == "internal"
    assert payload["logger_name"] == "myapp.service"
    assert capture.queue.empty()

    asyncio.run(_teardown(app))

    assert all(app.state.errorlog_handler not in logger.handlers for logger in app.state.errorlog_loggers)

    next_app, next_capture = installed_errorlog(["fast_domain", "myapp", "myapp.service"])
    logging.getLogger("myapp.service").warning("application error")

    assert next_capture.queue.get_nowait()["logger_name"] == "myapp.service"
