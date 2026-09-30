from __future__ import annotations

import threading
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from invoke import Collection, Task

from fast_domain import get_fast_domain_logger
from fast_domain.invoke import metadata as _metadata

__all__ = [
    "TaskRegistryNotReadyError",
    "TaskRegistrySnapshot",
    "build_task_registry",
    "clear_task_registry",
    "get_task_registry",
    "refresh_task_registry",
    "task_registry_lifespan",
]

logger = get_fast_domain_logger(__name__)


@dataclass(frozen=True)
class TaskRegistrySnapshot:
    collection: Collection
    tasks_by_name: dict[str, Task]
    api_metadata_payload: list[dict[str, Any]]
    health_metadata_payload: list[dict[str, Any]]
    cron_metadata: list[_metadata.TaskMetadata] = field(default_factory=list)


class TaskRegistryNotReadyError(RuntimeError):
    """Raised when the API task registry has not been built yet."""


_registry_lock = threading.RLock()
_registry_snapshot: TaskRegistrySnapshot | None = None


def _collect_snapshot_from_collection(collection: Collection) -> TaskRegistrySnapshot:
    tasks_by_name: dict[str, Task] = {}
    api_metadata_payload: list[dict[str, Any]] = []
    health_metadata_by_name: dict[str, dict[str, Any]] = {}
    cron_metadata: list[_metadata.TaskMetadata] = []

    def _walk(current: Collection, prefix: str) -> None:
        for task_name, task_obj in current.tasks.items():
            full_name = f"{prefix}.{task_name}" if prefix else task_name
            tasks_by_name[full_name] = task_obj

            api_enabled = bool(getattr(task_obj, "api_enabled", False))
            should_track = bool(getattr(task_obj, "should_track", False))
            arq_cron_raw = getattr(task_obj, "arq_cron", None)
            arq_random_raw = getattr(task_obj, "arq_random", None)

            if api_enabled:
                metadata = (
                    _metadata.build_task_metadata(
                        name=full_name,
                        task_obj=task_obj,
                        api_enabled=True,
                        arq_cron=arq_cron_raw,
                        arq_random=arq_random_raw,
                        include_parameters=True,
                    )
                )
                api_metadata_payload.append(metadata.to_dict())

            if api_enabled or (
                should_track and (arq_cron_raw or arq_random_raw)
            ):
                metadata = _metadata.build_task_metadata(
                    name=full_name,
                    task_obj=task_obj,
                    api_enabled=api_enabled,
                    arq_cron=arq_cron_raw,
                    arq_random=arq_random_raw,
                    include_parameters=False,
                )
                health_metadata_by_name.setdefault(full_name, metadata.to_dict())

            if arq_cron_raw:
                cron_metadata.append(
                    _metadata.build_task_metadata(
                        name=full_name,
                        task_obj=task_obj,
                        api_enabled=api_enabled,
                        arq_cron=arq_cron_raw,
                        include_parameters=False,
                    )
                )

        for namespace_name, sub_collection in current.collections.items():
            new_prefix = f"{prefix}.{namespace_name}" if prefix else namespace_name
            _walk(sub_collection, new_prefix)

    _walk(collection, "")
    return TaskRegistrySnapshot(
        collection=collection,
        tasks_by_name=tasks_by_name,
        api_metadata_payload=api_metadata_payload,
        health_metadata_payload=list(health_metadata_by_name.values()),
        cron_metadata=cron_metadata,
    )
def build_task_registry() -> TaskRegistrySnapshot:
    from fast_domain.invoke.loader import load_task_collection_from_config

    collection = load_task_collection_from_config()
    snapshot = _collect_snapshot_from_collection(collection)
    logger.info(
        "Task registry built: %s task(s), %s API-enabled task(s)",
        len(snapshot.tasks_by_name),
        len(snapshot.api_metadata_payload),
    )
    return snapshot


def refresh_task_registry() -> TaskRegistrySnapshot:
    snapshot = build_task_registry()
    global _registry_snapshot

    with _registry_lock:
        _registry_snapshot = snapshot

    return snapshot


def get_task_registry() -> TaskRegistrySnapshot:
    with _registry_lock:
        snapshot = _registry_snapshot

    if snapshot is None:
        raise TaskRegistryNotReadyError("Task registry has not been built yet")

    return snapshot


def clear_task_registry() -> None:
    global _registry_snapshot
    with _registry_lock:
        _registry_snapshot = None


@asynccontextmanager
async def task_registry_lifespan(app):
    refresh_task_registry()
    yield
