import logging

from repom.database import get_reusable_sync_transaction

from fast_domain.errorlog.capture import install_errorlog_logging
from fast_domain.errorlog.config import ErrorLogConfig
from fast_domain.errorlog.models import ErrorLog


def test_synchronous_capture_persists_warning_before_return_and_deduplicates(
    clean_error_logs,
):
    logger_name = "fast_domain.tests.synchronous_errorlog"
    message = "synchronous error-log warning"
    logging_capture = install_errorlog_logging(
        ErrorLogConfig(
            capture_logger_prefixes=[logger_name],
            persist_synchronously=True,
            dedup_window_seconds=60,
        )
    )

    try:
        logging.getLogger(logger_name).warning(message)

        with get_reusable_sync_transaction() as session:
            persisted_count = (
                session.query(ErrorLog)
                .filter(
                    ErrorLog.logger_name == logger_name,
                    ErrorLog.message == message,
                )
                .count()
            )

        assert persisted_count == 1
        assert logging_capture.capture.queue.empty()

        logging.getLogger(logger_name).warning(message)

        with get_reusable_sync_transaction() as session:
            persisted_count = (
                session.query(ErrorLog)
                .filter(
                    ErrorLog.logger_name == logger_name,
                    ErrorLog.message == message,
                )
                .count()
            )

        assert persisted_count == 1
    finally:
        logging_capture.stop()


def test_synchronous_errorlog_capture_fixture_persists_warning(
    clean_error_logs, synchronous_errorlog_capture
):
    logger_name = "fast_domain.tests.synchronous_errorlog_fixture"
    message = "synchronous fixture error-log warning"

    logging.getLogger(logger_name).warning(message)

    with get_reusable_sync_transaction() as session:
        persisted_count = (
            session.query(ErrorLog)
            .filter(
                ErrorLog.logger_name == logger_name,
                ErrorLog.message == message,
            )
            .count()
        )

    assert persisted_count == 1
