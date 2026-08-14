import asyncio
import logging
from types import SimpleNamespace

import basekit.logging as basekit_logging
import pytest

from fast_domain.errorlog.capture import (
    ErrorLogCapture,
    ErrorLogHandler,
    errorlog_lifespan,
    install_errorlog,
    install_errorlog_logging,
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


def test_handler_is_not_a_basekit_output_handler(capture):
    handler = ErrorLogHandler(capture)

    assert handler.basekit_configures_output is False


def test_capture_handler_does_not_prevent_basekit_logging_configuration(
    monkeypatch, tmp_path
):
    prefix = "errorlog_test_application"
    package_logger = logging.getLogger(prefix)
    original_handlers = package_logger.handlers[:]
    original_level = package_logger.level
    was_configured = prefix in basekit_logging._configured_logger_names
    monkeypatch.setattr(ErrorLogCapture, "_run", lambda self: self._stop.wait())

    for handler in original_handlers:
        package_logger.removeHandler(handler)
    basekit_logging._configured_logger_names.discard(prefix)
    logging_capture = install_errorlog_logging(_settings([prefix]))

    try:
        configured = basekit_logging.configure_default_logging(
            prefix,
            str(tmp_path / "application"),
        )

        assert configured is True
        assert logging_capture.handler in package_logger.handlers
        assert any(
            isinstance(handler, logging.FileHandler)
            for handler in package_logger.handlers
        )
    finally:
        logging_capture.stop()
        for handler in package_logger.handlers[:]:
            package_logger.removeHandler(handler)
            handler.close()
        for handler in original_handlers:
            package_logger.addHandler(handler)
        package_logger.setLevel(original_level)
        if was_configured:
            basekit_logging._configured_logger_names.add(prefix)
        else:
            basekit_logging._configured_logger_names.discard(prefix)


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


def test_install_logging_reuses_capture_and_handler(monkeypatch):
    prefix = "errorlog_test_idempotent"
    logger = logging.getLogger(prefix)
    monkeypatch.setattr(ErrorLogCapture, "_run", lambda self: self._stop.wait())
    first = install_errorlog_logging(_settings([prefix]))
    second = install_errorlog_logging(_settings([prefix]))

    try:
        logger.warning("one record")

        assert first.capture is second.capture
        assert logger.handlers.count(first.handler) == 1
        assert first.capture.queue.qsize() == 1
    finally:
        second.stop()
        first.stop()


def test_install_logging_adds_new_prefixes_to_shared_capture(monkeypatch):
    first_prefix = "errorlog_test_first"
    second_prefix = "errorlog_test_second"
    monkeypatch.setattr(ErrorLogCapture, "_run", lambda self: self._stop.wait())
    first = install_errorlog_logging(_settings([first_prefix]))
    second = install_errorlog_logging(_settings([second_prefix]))

    try:
        logging.getLogger(second_prefix).warning("second namespace")

        assert first.capture.queue.get_nowait()["logger_name"] == second_prefix
    finally:
        second.stop()
        first.stop()


def test_stopping_second_install_keeps_first_capture_live(monkeypatch):
    prefix = "errorlog_test_stop"
    monkeypatch.setattr(ErrorLogCapture, "_run", lambda self: self._stop.wait())
    first = install_errorlog_logging(_settings([prefix]))
    second = install_errorlog_logging(_settings([prefix]))

    second.stop()
    logging.getLogger(prefix).warning("still captured")

    try:
        assert first.capture.queue.get_nowait()["logger_name"] == prefix
        assert not first.capture._stop.is_set()
    finally:
        first.stop()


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
