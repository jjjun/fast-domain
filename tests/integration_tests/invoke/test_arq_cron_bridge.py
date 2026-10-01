import pytest
from repom.database import _db_manager

from fast_domain.arq.invoke_bridge import register_invoke_task_crons
from fast_domain.arq.worker_registry import WorkerRegistry
from fast_domain.invoke import task
from fast_domain.invoke.manager import TaskLogManager
from fast_domain.invoke.models import TaskLog, TaskStatus
from fast_domain.invoke.service import execute_task_object


@pytest.fixture
def setup_task_logs_table():
    with _db_manager.get_sync_transaction() as session:
        TaskLog.__table__.drop(bind=session.bind, checkfirst=True)
        TaskLog.__table__.create(bind=session.bind, checkfirst=True)
    yield
    with _db_manager.get_sync_transaction() as session:
        TaskLog.__table__.drop(bind=session.bind, checkfirst=True)


@pytest.mark.asyncio
async def test_invoke_task_cron_registration_executes_and_tracks(
    setup_task_logs_table,
    monkeypatch,
):
    @task(track=True, arq_cron={"hour": 3, "minute": 15})
    def nightly_cleanup(c):
        print("nightly cleanup")

    async def run_inline(
        task_obj,
        *,
        task_name,
        kwargs,
        require_api_enabled,
        tracking_mode,
        task_log_id=None,
        task_log_option_json=None,
    ):
        return execute_task_object(
            task_obj,
            task_name=task_name,
            kwargs=kwargs,
            require_api_enabled=require_api_enabled,
            tracking_mode=tracking_mode,
            task_log_id=task_log_id,
            task_log_option_json=task_log_option_json,
        )

    monkeypatch.setattr(
        "fast_domain.arq.invoke_bridge.execute_task_in_subprocess",
        run_inline,
    )

    registry = WorkerRegistry()
    register_invoke_task_crons(
        registry,
        tasks=[("ops.nightly-cleanup", nightly_cleanup)],
    )

    assert len(registry.cron_jobs) == 1
    cron_job = registry.cron_jobs[0]
    assert cron_job.name == "ops.nightly-cleanup"
    assert cron_job.hour == 3
    assert cron_job.minute == 15

    result = await cron_job.func({})

    assert result["status"] == "success"
    assert "nightly cleanup" in result["stdout"]
    assert result["task_log_id"] is not None

    with TaskLogManager._get_db_session() as session:
        task_log = session.get(TaskLog, result["task_log_id"])
        assert task_log is not None
        assert task_log.task_name == "ops.nightly-cleanup"
        assert task_log.status == TaskStatus.success.value
        assert task_log.error_type == ""
        assert task_log.option_json["execution_origin"] == "arq_cron"
        assert "nightly cleanup" in task_log.message


@pytest.mark.asyncio
async def test_invoke_task_cron_registration_executes_with_parameters_and_tracks(
    setup_task_logs_table,
    monkeypatch,
):
    @task(track=True, arq_cron={"hour": 3, "minute": 15, "parameters": {"limit": 12}})
    def nightly_cleanup(c, limit=5):
        print(f"nightly cleanup limit={limit}")

    async def run_inline(
        task_obj,
        *,
        task_name,
        kwargs,
        require_api_enabled,
        tracking_mode,
        task_log_id=None,
        task_log_option_json=None,
    ):
        return execute_task_object(
            task_obj,
            task_name=task_name,
            kwargs=kwargs,
            require_api_enabled=require_api_enabled,
            tracking_mode=tracking_mode,
            task_log_id=task_log_id,
            task_log_option_json=task_log_option_json,
        )

    monkeypatch.setattr(
        "fast_domain.arq.invoke_bridge.execute_task_in_subprocess",
        run_inline,
    )

    registry = WorkerRegistry()
    register_invoke_task_crons(
        registry,
        tasks=[("ops.nightly-cleanup", nightly_cleanup)],
    )

    result = await registry.cron_jobs[0].func({})

    assert result["status"] == "success"
    assert "limit=12" in result["stdout"]
    assert result["task_log_id"] is not None

    with TaskLogManager._get_db_session() as session:
        task_log = session.get(TaskLog, result["task_log_id"])
        assert task_log is not None
        assert task_log.task_name == "ops.nightly-cleanup"
        assert task_log.status == TaskStatus.success.value
        assert "limit=12" in task_log.message


@pytest.mark.asyncio
async def test_invoke_task_cron_registration_normalizes_system_exit_and_finalizes(
    setup_task_logs_table,
    monkeypatch,
):
    @task(track=True, arq_cron={"hour": 3, "minute": 15})
    def nightly_cleanup(c):
        raise SystemExit(7)

    async def run_inline(
        task_obj,
        *,
        task_name,
        kwargs,
        require_api_enabled,
        tracking_mode,
        task_log_id=None,
        task_log_option_json=None,
    ):
        return execute_task_object(
            task_obj,
            task_name=task_name,
            kwargs=kwargs,
            require_api_enabled=require_api_enabled,
            tracking_mode=tracking_mode,
            task_log_id=task_log_id,
            task_log_option_json=task_log_option_json,
        )

    monkeypatch.setattr(
        "fast_domain.arq.invoke_bridge.execute_task_in_subprocess",
        run_inline,
    )

    registry = WorkerRegistry()
    register_invoke_task_crons(
        registry,
        tasks=[("ops.nightly-cleanup", nightly_cleanup)],
    )

    cron_job = registry.cron_jobs[0]
    result = await cron_job.func({})

    assert result["status"] == "error"
    assert result["error_type"] == "SystemExit"
    assert result["error_message"] == "7"
    assert result["task_log_id"] is not None

    with TaskLogManager._get_db_session() as session:
        task_log = session.get(TaskLog, result["task_log_id"])
        assert task_log is not None
        assert task_log.task_name == "ops.nightly-cleanup"
        assert task_log.status == TaskStatus.error.value
        assert task_log.error_type == "SystemExit"
        assert "traceback" in (task_log.option_json or {})
