"""Invalid ``parameters`` in ``arq_cron`` and ``arq_random`` schedule metadata.

``register_invoke_task_crons`` and ``register_invoke_task_random`` treat an
invalid schedule the same way, so every case runs for both.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable

import pytest
from basekit.discovery import DiscoveryFailure

from fast_domain.arq.invoke_bridge import (
    register_invoke_task_crons,
    register_invoke_task_random,
)
from fast_domain.arq.worker_registry import WorkerRegistry
from fast_domain.config import config
from fast_domain.discovery import DiscoveryStrictError
from fast_domain.invoke import task

_BRIDGE_LOGGER = "fast_domain.arq.invoke_bridge"
_WRONG_TYPE = "Invalid task execution parameter value(s): mode must be str, got int."
_UNKNOWN_NAME = (
    "Unknown task execution parameter(s): unknown. Allowed parameter(s): mode."
)


@dataclass(frozen=True)
class _Schedule:
    name: str
    register: Callable[..., None]
    metadata: dict[str, Any]

    def task(self, parameters: dict[str, Any] | None = None, **options: Any):
        metadata = dict(self.metadata)
        if parameters is not None:
            metadata["parameters"] = parameters

        @task(**{self.name: metadata}, **options)
        def scheduled(c, mode="incremental"):
            pass

        return scheduled

    def registry_names(self, *task_names: str) -> tuple[list[str], list[str]]:
        """Job names and cron names this schedule registers for ``task_names``."""
        if self.name == "arq_cron":
            return [], list(task_names)
        return (
            [f"invoke_random_task:{task_name}" for task_name in task_names],
            [f"invoke_random_planner:{task_name}" for task_name in task_names],
        )

    def failure(self, task_name: str, reason: str) -> DiscoveryFailure:
        return DiscoveryFailure(
            target=__name__,
            target_type="module",
            exception_type="InvalidTaskExecutionParametersError",
            message=f"{self.name} registration for task '{task_name}' failed: {reason}",
        )


@pytest.fixture(
    params=[
        _Schedule("arq_cron", register_invoke_task_crons, {"minute": 0}),
        _Schedule(
            "arq_random", register_invoke_task_random, {"runs": 1, "window": "1d"}
        ),
    ],
    ids=lambda schedule: schedule.name,
)
def schedule(request) -> _Schedule:
    return request.param


def _registry_names(registry: WorkerRegistry) -> tuple[list[str], list[str]]:
    return (
        [job.name for job in registry.jobs],
        [cron_job.name for cron_job in registry.cron_jobs],
    )


def _mixed_tasks(schedule: _Schedule) -> list[tuple[str, Any]]:
    return [
        ("ops.wrong-type", schedule.task({"mode": 1})),
        ("ops.first-valid", schedule.task()),
        ("ops.unknown-name", schedule.task({"unknown": "value"})),
        ("ops.second-valid", schedule.task({"mode": "full"})),
    ]


def test_invalid_schedule_is_logged_and_skipped(schedule, caplog):
    registry = WorkerRegistry()
    caller_failures: list[DiscoveryFailure] = []

    with caplog.at_level(logging.DEBUG, logger=_BRIDGE_LOGGER):
        result = schedule.register(
            registry,
            tasks=_mixed_tasks(schedule),
            discovery_failures=caller_failures,
        )

    assert result is None
    # How it works today, not a requirement: without strict discovery the
    # caller's list receives nothing; the failures are only logged.
    assert caller_failures == []
    assert _registry_names(registry) == schedule.registry_names(
        "ops.first-valid", "ops.second-valid"
    )
    assert [
        (record.name, record.levelname, record.getMessage())
        for record in caplog.records
    ] == [
        (
            _BRIDGE_LOGGER,
            "ERROR",
            f"Skipping {schedule.name} registration for task ops.wrong-type: "
            f"{_WRONG_TYPE}",
        ),
        (
            _BRIDGE_LOGGER,
            "ERROR",
            f"Skipping {schedule.name} registration for task ops.unknown-name: "
            f"{_UNKNOWN_NAME}",
        ),
    ]
    assert [record.schedule_discovery_failure for record in caplog.records] == [
        schedule.failure("ops.wrong-type", _WRONG_TYPE).to_dict(),
        schedule.failure("ops.unknown-name", _UNKNOWN_NAME).to_dict(),
    ]
    # The error log stores the function a captured record came from. This
    # records the name stored today; nothing documents it as a contract.
    assert {record.funcName for record in caplog.records} == {
        schedule.register.__name__
    }


def test_timeout_warning_comes_before_the_skip_error(schedule, caplog):
    remote = schedule.task(
        {"mode": 1},
        resource="remote-browser",
        resource_policy="remote_fail_closed",
    )

    with caplog.at_level(logging.DEBUG, logger=_BRIDGE_LOGGER):
        schedule.register(WorkerRegistry(), tasks=[("ops.remote", remote)])

    # How it works today, not a requirement: the order of the two log lines.
    assert [record.levelname for record in caplog.records] == ["WARNING", "ERROR"]
    assert caplog.records[0].getMessage().startswith(
        "remote_fail_closed task ops.remote "
    )
    assert caplog.records[1].getMessage().startswith(
        f"Skipping {schedule.name} registration for task ops.remote: "
    )


def test_strict_discovery_raises_every_failure_after_visiting_all_tasks(
    schedule, monkeypatch, caplog
):
    monkeypatch.setattr(config, "discovery_strict", True)
    registry = WorkerRegistry()

    with caplog.at_level(logging.DEBUG, logger=_BRIDGE_LOGGER):
        with pytest.raises(DiscoveryStrictError) as exc_info:
            schedule.register(registry, tasks=_mixed_tasks(schedule))

    wrong_type = schedule.failure("ops.wrong-type", _WRONG_TYPE)
    unknown_name = schedule.failure("ops.unknown-name", _UNKNOWN_NAME)
    assert type(exc_info.value) is DiscoveryStrictError
    assert exc_info.value.failures == (wrong_type, unknown_name)
    assert str(exc_info.value) == (
        "Discovery failed with 2 error(s): "
        f"module '{__name__}' failed with InvalidTaskExecutionParametersError: "
        f"{wrong_type.message}; "
        f"module '{__name__}' failed with InvalidTaskExecutionParametersError: "
        f"{unknown_name.message}"
    )
    # How it works today, not a requirement: the valid tasks are registered
    # before the error is raised, and strict discovery logs nothing itself.
    assert _registry_names(registry) == schedule.registry_names(
        "ops.first-valid", "ops.second-valid"
    )
    assert caplog.records == []


def test_strict_discovery_appends_to_the_caller_list_without_raising(
    schedule, monkeypatch, caplog
):
    monkeypatch.setattr(config, "discovery_strict", True)
    registry = WorkerRegistry()
    earlier = DiscoveryFailure(
        target="project.models",
        target_type="module",
        exception_type="ImportError",
        message="earlier failure",
    )
    caller_failures = [earlier]

    with caplog.at_level(logging.DEBUG, logger=_BRIDGE_LOGGER):
        result = schedule.register(
            registry,
            tasks=_mixed_tasks(schedule),
            discovery_failures=caller_failures,
        )

    assert result is None
    assert caller_failures == [
        earlier,
        schedule.failure("ops.wrong-type", _WRONG_TYPE),
        schedule.failure("ops.unknown-name", _UNKNOWN_NAME),
    ]
    assert _registry_names(registry) == schedule.registry_names(
        "ops.first-valid", "ops.second-valid"
    )
    assert caplog.records == []


def test_strict_discovery_without_failures_registers_and_returns(
    schedule, monkeypatch
):
    monkeypatch.setattr(config, "discovery_strict", True)
    registry = WorkerRegistry()

    result = schedule.register(registry, tasks=[("ops.valid", schedule.task())])

    assert result is None
    assert _registry_names(registry) == schedule.registry_names("ops.valid")
