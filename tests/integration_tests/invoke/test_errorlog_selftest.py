from types import SimpleNamespace

import pytest
from invoke.exceptions import Exit
from repom.database import get_reusable_sync_transaction

from fast_domain.arq import dependencies
from fast_domain.arq.invoke_bridge import create_invoke_job_task, get_invoke_job_name
from fast_domain.config import config
from fast_domain.errorlog.capture import install_errorlog_logging
from fast_domain.errorlog.config import ErrorLogConfig
from fast_domain.errorlog.models import ErrorLog
from fast_domain.invoke import service
from fast_domain.invoke.tasks import tasks as invoke_tasks


class InlineWorkerRedis:
    def __init__(self, worker_job):
        self.worker_job = worker_job
        self.job_name = None
        self.kwargs = None

    async def enqueue_job(self, job_name, **kwargs):
        self.job_name = job_name
        self.kwargs = kwargs
        await self.worker_job(
            {},
            task_log_id=kwargs["task_log_id"],
            kwargs=kwargs["kwargs"],
        )
        return SimpleNamespace(job_id="inline-worker-job")


@pytest.mark.parametrize(
    ("capture_enabled", "timeout_seconds", "expected_exit_code"),
    [
        (True, 2.0, 0),
        (False, 0.05, 1),
    ],
)
def test_errorlog_selftest_checks_worker_capture_end_to_end(
    clean_error_logs,
    clean_task_logs,
    monkeypatch,
    run_inline,
    capture_enabled,
    timeout_seconds,
    expected_exit_code,
):
    monkeypatch.setattr(config.errorlog, "enable", capture_enabled)
    monkeypatch.setattr(invoke_tasks, "refresh_task_registry", lambda: None)
    monkeypatch.setattr(
        service,
        "get_task_by_name",
        lambda task_name: (
            invoke_tasks.errorlog_selftest_probe
            if task_name == "tasks.errorlog-selftest-probe"
            else None
        ),
    )

    worker_job = create_invoke_job_task(
        "tasks.errorlog-selftest-probe",
        invoke_tasks.errorlog_selftest_probe,
    )
    redis = InlineWorkerRedis(worker_job)

    async def get_redis_pool():
        return redis

    monkeypatch.setattr(dependencies, "get_redis_pool", get_redis_pool)
    monkeypatch.setattr(
        "fast_domain.arq.invoke_bridge.execute_task_in_subprocess",
        run_inline,
    )

    logging_capture = None
    if capture_enabled:
        logging_capture = install_errorlog_logging(
            ErrorLogConfig(
                queue_size=10,
                batch_size=10,
                flush_interval_seconds=0.01,
                dedup_window_seconds=0,
            )
        )
        # Persist in the emitting thread instead of the capture writer thread:
        # the shared in-memory SQLite test connection cannot serve the writer
        # thread and the enqueue threadpool at the same time ("cannot start a
        # transaction within a transaction"). Production uses pooled
        # PostgreSQL connections, so this only removes a fixture-level race.
        monkeypatch.setattr(
            type(logging_capture.capture),
            "submit",
            lambda self, payload: self._persist([payload]),
        )

    try:
        if expected_exit_code:
            with pytest.raises(Exit) as exc_info:
                invoke_tasks.errorlog_selftest.body(
                    None,
                    timeout_seconds=timeout_seconds,
                )
            assert exc_info.value.code == expected_exit_code
        else:
            result = invoke_tasks.errorlog_selftest.body(
                None,
                timeout_seconds=timeout_seconds,
            )
            assert result["captured"] is True

        assert redis.job_name == get_invoke_job_name("tasks.errorlog-selftest-probe")
        marker = redis.kwargs["kwargs"]["marker"]
        with get_reusable_sync_transaction() as session:
            captured_log = (
                session.query(ErrorLog)
                .filter(
                    ErrorLog.logger_name == "fast_domain.errorlog.selftest",
                    ErrorLog.message == f"ErrorLog capture self-test marker={marker}",
                )
                .first()
            )

        assert (captured_log is not None) is capture_enabled
    finally:
        if logging_capture is not None:
            logging_capture.stop()
