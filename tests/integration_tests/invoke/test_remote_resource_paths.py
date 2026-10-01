"""Real PostgreSQL ownership across adapters; Redis/process transport is stubbed."""

# ruff: noqa: F811 - pytest injects the imported fixtures by parameter name.

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from invoke import Collection
from sqlalchemy import select
from sqlalchemy.orm import Session

from fast_domain.arq import invoke_bridge
from fast_domain.config import config
from fast_domain.invoke import service, task
from fast_domain.invoke.executor import TrackedExecutor
from fast_domain.invoke.models import RemoteResourceOwnership, TaskLog
from fast_domain.invoke.subprocess_runner import (
    mark_task_log_cancelled,
    mark_task_log_failed,
)
from tests.integration_tests.invoke.test_remote_resources_postgres import (
    POSTGRES_URL,
    manager,  # noqa: F401 - imported pytest fixture
    postgres_schema,  # noqa: F401 - imported pytest fixture
)

pytestmark = [
    pytest.mark.allow_network,
    pytest.mark.skipif(
        not POSTGRES_URL, reason="FAST_DOMAIN_TEST_POSTGRES_URL required"
    ),
]


@pytest.fixture
def remote_task(monkeypatch, manager):
    monkeypatch.setattr(config.tasks, "enable_tracking", False)
    monkeypatch.setattr(config.tasks, "check_duplicate", False)
    monkeypatch.setattr(config.errorlog, "enable", False)

    @task(
        track=False,
        api_enabled=True,
        resource="adapter-key",
        resource_policy="remote_fail_closed",
    )
    def remote(c):
        return "remote submitted"

    return remote


def assert_quarantined(engine):
    with Session(engine) as session:
        ownership = session.scalar(select(RemoteResourceOwnership))
        assert ownership.status == "quarantined"
        assert session.get(TaskLog, ownership.task_log_id).status == "success"


def test_cli_tracks_remote_resource_even_when_task_tracking_disabled(
    remote_task, postgres_schema
):
    executor = TrackedExecutor(Collection(remote_task))
    executor.execute("remote")
    assert_quarantined(postgres_schema)


def test_sync_api_tracks_remote_resource_when_global_tracking_disabled(
    remote_task, postgres_schema
):
    result = service.execute_task_object(
        remote_task,
        task_name="remote",
        require_api_enabled=True,
        tracking_mode="api",
    )
    assert result.status == "success"
    assert result.task_log_id is not None
    assert_quarantined(postgres_schema)


async def inline_subprocess(task_obj, **kwargs):
    kwargs.pop("timeout_seconds", None)
    return service.execute_task_object(task_obj, **kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize("schedule", ["cron", "random"])
async def test_scheduled_adapters_keep_remote_ownership(
    remote_task,
    postgres_schema,
    monkeypatch,
    schedule,
):
    monkeypatch.setattr(invoke_bridge, "execute_task_in_subprocess", inline_subprocess)
    factory = (
        invoke_bridge.create_invoke_cron_task
        if schedule == "cron"
        else invoke_bridge.create_invoke_random_task
    )
    result = await factory("remote", remote_task)({})
    assert result["status"] == "success"
    assert_quarantined(postgres_schema)


@pytest.mark.asyncio
async def test_enqueue_then_worker_preserves_same_claim(
    remote_task, postgres_schema, monkeypatch
):
    monkeypatch.setattr(service, "get_task_by_name", lambda _: remote_task)
    redis = SimpleNamespace(
        enqueue_job=AsyncMock(return_value=SimpleNamespace(job_id="job-398"))
    )
    monkeypatch.setattr(
        "fast_domain.arq.dependencies.get_redis_pool", AsyncMock(return_value=redis)
    )
    queued = await service.enqueue_invoke_task("remote")
    with Session(postgres_schema) as session:
        ownership = session.scalar(select(RemoteResourceOwnership))
        token = ownership.token
        assert ownership.status == "held"
        assert ownership.task_log_id == queued["task_log_id"]
        assert session.get(TaskLog, ownership.task_log_id).status == "queued"
    monkeypatch.setattr(invoke_bridge, "execute_task_in_subprocess", inline_subprocess)
    result = await invoke_bridge.create_invoke_job_task("remote", remote_task)(
        {},
        task_log_id=queued["task_log_id"],
    )
    assert result["status"] == "success"
    assert result["task_log_id"] == queued["task_log_id"]
    assert_quarantined(postgres_schema)
    with Session(postgres_schema) as session:
        assert session.scalar(select(RemoteResourceOwnership)).token == token


@pytest.mark.asyncio
async def test_enqueue_failure_releases_unclaimed_remote_resource(
    remote_task, postgres_schema, monkeypatch
):
    monkeypatch.setattr(service, "get_task_by_name", lambda _: remote_task)
    monkeypatch.setattr(
        "fast_domain.arq.dependencies.get_redis_pool",
        AsyncMock(side_effect=RuntimeError("Redis unavailable")),
    )

    with pytest.raises(RuntimeError, match="Redis unavailable"):
        await service.enqueue_invoke_task("remote")

    with Session(postgres_schema) as session:
        ownership = session.scalar(select(RemoteResourceOwnership))
        assert ownership.status == "released"
        assert session.get(TaskLog, ownership.task_log_id).status == "error"


def test_child_exit_before_mark_running_releases_unclaimed_remote_resource(
    manager, postgres_schema
):
    log_id = manager.create(
        "remote",
        status="queued",
        resource_keys=("adapter-key",),
        resource_policy="remote_fail_closed",
    )

    mark_task_log_failed(log_id, RuntimeError("subprocess bootstrap failed"))

    with Session(postgres_schema) as session:
        ownership = session.scalar(select(RemoteResourceOwnership))
        assert ownership.status == "released"
        assert session.get(TaskLog, log_id).status == "error"


def test_cancellation_before_claim_releases_unclaimed_remote_resource(
    manager, postgres_schema
):
    log_id = manager.create(
        "remote",
        status="queued",
        resource_keys=("adapter-key",),
        resource_policy="remote_fail_closed",
    )

    mark_task_log_cancelled(log_id, asyncio.CancelledError())

    with Session(postgres_schema) as session:
        ownership = session.scalar(select(RemoteResourceOwnership))
        assert ownership.status == "released"
        assert session.get(TaskLog, log_id).status == "error"


@pytest.mark.parametrize("completion", ["failure", "timeout", "cancellation"])
def test_terminal_claimed_remote_resource_is_quarantined(
    manager, postgres_schema, completion
):
    log_id = manager.create(
        "remote",
        status="queued",
        resource_keys=("adapter-key",),
        resource_policy="remote_fail_closed",
    )
    assert manager.mark_running(log_id)

    if completion == "failure":
        mark_task_log_failed(log_id, RuntimeError("task failed"))
    elif completion == "timeout":
        mark_task_log_cancelled(log_id, asyncio.TimeoutError())
    else:
        mark_task_log_cancelled(log_id, asyncio.CancelledError())

    with Session(postgres_schema) as session:
        ownership = session.scalar(select(RemoteResourceOwnership))
        assert ownership.status == "quarantined"
        assert session.get(TaskLog, log_id).status == "error"


def test_finalized_unclaimed_log_fences_late_worker_claim(manager, postgres_schema):
    log_id = manager.create(
        "remote",
        status="queued",
        resource_keys=("adapter-key",),
        resource_policy="remote_fail_closed",
    )

    manager.finalize(log_id)

    assert manager.mark_running(log_id) is False
    with Session(postgres_schema) as session:
        assert session.scalar(select(RemoteResourceOwnership)).status == "released"


def test_missing_execution_claimed_keeps_remote_resource_quarantined(
    manager, postgres_schema
):
    log_id = manager.create(
        "remote",
        status="queued",
        resource_keys=("adapter-key",),
        resource_policy="remote_fail_closed",
    )
    with Session(postgres_schema) as session:
        log = session.get(TaskLog, log_id)
        log.option_json = {
            key: value
            for key, value in log.option_json.items()
            if key != "execution_claimed"
        }
        session.commit()

    manager.finalize(log_id)

    with Session(postgres_schema) as session:
        assert session.scalar(select(RemoteResourceOwnership)).status == "quarantined"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "exception_type", [asyncio.CancelledError, asyncio.TimeoutError]
)
async def test_worker_cancellation_adapter_quarantines_remote_resource(
    remote_task,
    postgres_schema,
    manager,
    monkeypatch,
    exception_type,
):
    log_id = manager.create(
        "remote",
        status="queued",
        resource_keys=("adapter-key",),
        resource_policy="remote_fail_closed",
    )
    assert manager.mark_running(log_id)
    monkeypatch.setattr(
        invoke_bridge,
        "execute_task_in_subprocess",
        AsyncMock(side_effect=exception_type()),
    )
    with pytest.raises(exception_type):
        await invoke_bridge.create_invoke_job_task("remote", remote_task)(
            {}, task_log_id=log_id
        )
    with Session(postgres_schema) as session:
        assert session.get(TaskLog, log_id).status == "error"
        assert session.scalar(select(RemoteResourceOwnership)).status == "quarantined"
