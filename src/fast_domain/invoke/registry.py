from __future__ import annotations

import threading
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from basekit.logging import get_logger
from invoke import Collection, Task

from fast_domain.config import config
from fast_domain.invoke.metadata import (
    TaskMetadata,
    TaskParameterMetadata,
    build_task_metadata,
)

# Compatibility re-exports: prefer importing metadata types from
# fast_domain.invoke.metadata in new code.
__all__ = [
    "TaskMetadata",
    "TaskParameterMetadata",
    "TaskRegistryNotReadyError",
    "TaskRegistrySnapshot",
    "build_task_registry",
    "clear_task_registry",
    "get_task_registry",
    "refresh_task_registry",
    "task_registry_lifespan",
]

logger = get_logger(
    __name__.removeprefix("fast_domain."),
    logger_name="fast_domain",
    log_file_path=config.log_file_path,
    sqlalchemy_echo=getattr(config, "enable_sqlalchemy_echo", False),
    sqlalchemy_echo_level=getattr(config, "sqlalchemy_echo_level", "INFO"),
)


@dataclass(frozen=True)
class TaskRegistrySnapshot:
    collection: Collection
    tasks_by_name: dict[str, Task]
    api_metadata: list[TaskMetadata]
    api_metadata_payload: list[dict[str, Any]] = field(default_factory=list)
    cron_metadata: list[TaskMetadata] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.api_metadata_payload and self.api_metadata:
            object.__setattr__(
                self,
                "api_metadata_payload",
                [metadata.to_dict() for metadata in self.api_metadata],
            )


class TaskRegistryNotReadyError(RuntimeError):
    """Raised when the API task registry has not been built yet."""


_registry_lock = threading.RLock()
_registry_snapshot: TaskRegistrySnapshot | None = None


def _collect_snapshot_from_collection(collection: Collection) -> TaskRegistrySnapshot:
    tasks_by_name: dict[str, Task] = {}
    task_names_by_identity: dict[int, list[str]] = {}
    task_by_identity: dict[int, Task] = {}
    api_metadata: list[TaskMetadata] = []
    cron_metadata: list[TaskMetadata] = []

    def _walk(current: Collection, prefix: str) -> None:
        for task_name, task_obj in current.tasks.items():
            full_name = f"{prefix}.{task_name}" if prefix else task_name
            tasks_by_name[full_name] = task_obj
            task_identity = id(task_obj)
            task_names_by_identity.setdefault(task_identity, []).append(full_name)
            task_by_identity.setdefault(task_identity, task_obj)

            api_enabled = bool(getattr(task_obj, "api_enabled", False))
            arq_cron_raw = getattr(task_obj, "arq_cron", None)
            arq_random_raw = getattr(task_obj, "arq_random", None)

            if api_enabled:
                api_metadata.append(
                    build_task_metadata(
                        name=full_name,
                        task_obj=task_obj,
                        api_enabled=True,
                        arq_cron=arq_cron_raw,
                        arq_random=arq_random_raw,
                        include_parameters=True,
                    )
                )

            if arq_cron_raw:
                cron_metadata.append(
                    build_task_metadata(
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
    _warn_duplicate_task_exports(task_names_by_identity, task_by_identity)
    return TaskRegistrySnapshot(
        collection=collection,
        tasks_by_name=tasks_by_name,
        api_metadata=api_metadata,
        api_metadata_payload=[metadata.to_dict() for metadata in api_metadata],
        cron_metadata=cron_metadata,
    )


def _warn_duplicate_task_exports(
    task_names_by_identity: dict[int, list[str]],
    task_by_identity: dict[int, Task],
) -> None:
    for task_identity, task_names in task_names_by_identity.items():
        if len(task_names) < 2:
            continue

        task_obj = task_by_identity[task_identity]
        task_context = _describe_task_context(task_obj)
        logger.warning(
            "Duplicate invoke task export detected for %s: %s. "
            "The same Task object is registered under multiple names; discovery "
            "output is unchanged. If this is accidental, avoid re-exporting the "
            "Task object or set __fast_domain_skip_task_collection__ = True on "
            "re-export-only modules.",
            task_context,
            ", ".join(task_names),
            extra={
                "duplicate_task_names": list(task_names),
                "task_context": task_context,
            },
        )


def _describe_task_context(task_obj: Task) -> str:
    body = getattr(task_obj, "body", None)
    module_name = getattr(body, "__module__", None)
    qualified_name = getattr(body, "__qualname__", None) or getattr(
        body,
        "__name__",
        None,
    )

    if module_name and qualified_name:
        return f"{module_name}.{qualified_name}"
    if qualified_name:
        return qualified_name

    task_name = getattr(task_obj, "name", None)
    return str(task_name or "<unknown task>")


def build_task_registry() -> TaskRegistrySnapshot:
    from fast_domain.invoke.loader import load_task_collection_from_config

    collection = load_task_collection_from_config()
    snapshot = _collect_snapshot_from_collection(collection)
    logger.info(
        "Task registry built: %s task(s), %s API-enabled task(s)",
        len(snapshot.tasks_by_name),
        len(snapshot.api_metadata),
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
