from __future__ import annotations

import inspect
import json
import threading
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from basekit.logging import get_logger
from invoke import Collection, Task

from fast_domain.config import config

logger = get_logger(
    __name__.removeprefix("fast_domain."),
    logger_name="fast_domain",
    log_file_path=config.log_file_path,
    sqlalchemy_echo=getattr(config, "enable_sqlalchemy_echo", False),
    sqlalchemy_echo_level=getattr(config, "sqlalchemy_echo_level", "INFO"),
)


@dataclass(frozen=True)
class TaskParameterMetadata:
    api_name: str
    cli_names: list[str] = field(default_factory=list)
    kind: str = "str"
    required: bool = False
    default: Any = None
    help: Optional[str] = None
    positional: bool = False
    value_optional: bool = False
    iterable: bool = False
    incrementable: bool = False

    def to_dict(self) -> dict:
        return {
            "api_name": self.api_name,
            "cli_names": list(self.cli_names),
            "kind": self.kind,
            "required": self.required,
            "default": self.default,
            "help": self.help,
            "positional": self.positional,
            "value_optional": self.value_optional,
            "iterable": self.iterable,
            "incrementable": self.incrementable,
        }


@dataclass(frozen=True)
class TaskMetadata:
    name: str
    doc: Optional[str] = None
    track: bool = False
    api_enabled: bool = False
    is_running: bool = False
    arq_cron: Optional[Dict[str, Any]] = None
    arq_random: Optional[Dict[str, Any]] = None
    parameters: list[TaskParameterMetadata] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = {
            "name": self.name,
            "doc": self.doc,
            "track": self.track,
            "api_enabled": self.api_enabled,
            "is_running": self.is_running,
            "parameters": [parameter.to_dict() for parameter in self.parameters],
        }
        if self.arq_cron is not None:
            d["arq_cron"] = dict(self.arq_cron)
        if self.arq_random is not None:
            d["arq_random"] = dict(self.arq_random)
        return d


@dataclass(frozen=True)
class TaskRegistrySnapshot:
    collection: Collection
    tasks_by_name: dict[str, Task]
    api_metadata: list[TaskMetadata]
    cron_metadata: list[TaskMetadata] = field(default_factory=list)


class TaskRegistryNotReadyError(RuntimeError):
    """Raised when the API task registry has not been built yet."""


_registry_lock = threading.RLock()
_registry_snapshot: TaskRegistrySnapshot | None = None


def _normalize_task_doc(task_obj: Task) -> Optional[str]:
    help_value = getattr(task_obj, "help", None)

    if isinstance(help_value, str):
        return help_value or None

    body = getattr(task_obj, "body", None)
    docstring = inspect.getdoc(body) if body is not None else None
    if docstring:
        return docstring

    if isinstance(help_value, dict):
        help_lines = [
            f"{key}: {value}"
            for key, value in help_value.items()
            if isinstance(key, str) and isinstance(value, str)
        ]
        return "\n".join(help_lines) or None

    if help_value is None:
        return None

    return str(help_value)


def _json_safe_default(value: Any) -> Any:
    if value is inspect.Signature.empty:
        return None

    try:
        return json.loads(json.dumps(value, allow_nan=False))
    except (TypeError, ValueError):
        return None


def _display_kind(kind: Any, *, iterable: bool) -> str:
    if iterable:
        return "list"
    if kind is bool:
        return "bool"
    if kind is int:
        return "int"
    if kind is float:
        return "float"
    if kind is str:
        return "str"
    if kind in (list, tuple, set):
        return "list"
    return getattr(kind, "__name__", str(kind))


def _extract_task_parameter_metadata(task_obj: Task) -> list[TaskParameterMetadata]:
    signature = task_obj.argspec(task_obj.body)
    signature_parameters = signature.parameters
    original_help = getattr(task_obj, "help", None)

    if isinstance(original_help, dict):
        task_obj.help = dict(original_help)
    else:
        task_obj.help = {}

    try:
        arguments = task_obj.get_arguments()
    finally:
        task_obj.help = original_help

    iterable_names = set(getattr(task_obj, "iterable", ()) or ())
    metadata: list[TaskParameterMetadata] = []

    for argument in arguments:
        api_name = argument.name
        parameter = signature_parameters.get(api_name)
        default = (
            parameter.default
            if parameter is not None
            else getattr(argument, "default", inspect.Signature.empty)
        )
        required = default is inspect.Signature.empty
        iterable = api_name in iterable_names

        metadata.append(
            TaskParameterMetadata(
                api_name=api_name,
                cli_names=list(argument.names),
                kind=_display_kind(argument.kind, iterable=iterable),
                required=required,
                default=_json_safe_default(default),
                help=argument.help,
                positional=bool(argument.positional),
                value_optional=bool(argument.optional),
                iterable=iterable,
                incrementable=bool(argument.incrementable),
            )
        )

    return metadata


def _collect_snapshot_from_collection(collection: Collection) -> TaskRegistrySnapshot:
    tasks_by_name: dict[str, Task] = {}
    api_metadata: list[TaskMetadata] = []
    cron_metadata: list[TaskMetadata] = []

    def _walk(current: Collection, prefix: str) -> None:
        for task_name, task_obj in current.tasks.items():
            full_name = f"{prefix}.{task_name}" if prefix else task_name
            tasks_by_name[full_name] = task_obj

            api_enabled = bool(getattr(task_obj, "api_enabled", False))
            arq_cron_raw = getattr(task_obj, "arq_cron", None)
            arq_cron = dict(arq_cron_raw) if arq_cron_raw else None
            arq_random_raw = getattr(task_obj, "arq_random", None)
            arq_random = dict(arq_random_raw) if arq_random_raw else None

            if api_enabled:
                api_metadata.append(
                    TaskMetadata(
                        name=full_name,
                        doc=_normalize_task_doc(task_obj),
                        track=bool(getattr(task_obj, "should_track", False)),
                        api_enabled=True,
                        arq_cron=arq_cron,
                        arq_random=arq_random,
                        parameters=_extract_task_parameter_metadata(task_obj),
                    )
                )

            if arq_cron_raw:
                cron_metadata.append(
                    TaskMetadata(
                        name=full_name,
                        doc=_normalize_task_doc(task_obj),
                        track=bool(getattr(task_obj, "should_track", False)),
                        api_enabled=api_enabled,
                        arq_cron=arq_cron,
                    )
                )

        for namespace_name, sub_collection in current.collections.items():
            new_prefix = f"{prefix}.{namespace_name}" if prefix else namespace_name
            _walk(sub_collection, new_prefix)

    _walk(collection, "")
    return TaskRegistrySnapshot(
        collection=collection,
        tasks_by_name=tasks_by_name,
        api_metadata=api_metadata,
        cron_metadata=cron_metadata,
    )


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
