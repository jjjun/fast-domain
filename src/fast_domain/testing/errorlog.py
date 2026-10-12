"""Error-log helpers for tests."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fast_domain.errorlog.capture import ErrorLogLogging, install_errorlog_logging
from fast_domain.errorlog.config import ErrorLogConfig


@contextmanager
def synchronous_errorlog_capture(**config_overrides: Any) -> Iterator[ErrorLogLogging]:
    """Install synchronous error-log capture for tests and stop it on exit.

    ``persist_synchronously`` is always ``True``; ``dedup_window_seconds``
    defaults to ``0`` so every captured record is written, but it can be
    overridden. Error-log capture is a process-wide singleton: when another
    holder (for example an app created by ``create_app`` with
    ``config.errorlog.enable``) already installed asynchronous capture, its
    settings stay in effect and this helper raises instead of silently
    returning an asynchronous capture. Enter the helper before creating the
    app, or set ``config.errorlog.persist_synchronously = True`` in the test
    configuration.
    """
    settings = ErrorLogConfig(
        **{
            "dedup_window_seconds": 0,
            **config_overrides,
            "persist_synchronously": True,
        }
    )
    logging_capture = install_errorlog_logging(settings)
    try:
        if not getattr(logging_capture.capture.settings, "persist_synchronously", False):
            raise RuntimeError(
                "error-log capture is already installed with asynchronous settings; "
                "enter synchronous_errorlog_capture before creating the app or set "
                "config.errorlog.persist_synchronously = True"
            )
        yield logging_capture
    finally:
        logging_capture.stop()
