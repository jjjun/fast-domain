from __future__ import annotations

import inspect
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from invoke import Task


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
    expected_outcome: Optional[Dict[str, Any]] = None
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
            d["arq_cron"] = deepcopy(self.arq_cron)
        if self.arq_random is not None:
            d["arq_random"] = deepcopy(self.arq_random)
        if self.expected_outcome is not None:
            d["expected_outcome"] = deepcopy(self.expected_outcome)
        return d


_UNSET: Any = object()


def build_task_metadata(
    name: str,
    task_obj: Task,
    *,
    api_enabled: bool | None = None,
    arq_cron: Any = _UNSET,
    arq_random: Any = _UNSET,
    include_parameters: bool = True,
) -> TaskMetadata:
    """Build public metadata for an invoke task."""
    from fast_domain.invoke.parameter_metadata import extract_task_parameter_metadata

    parameters = extract_task_parameter_metadata(task_obj) if include_parameters else []

    return TaskMetadata(
        name=name,
        doc=normalize_task_doc(task_obj),
        track=bool(getattr(task_obj, "should_track", False)),
        api_enabled=(
            bool(getattr(task_obj, "api_enabled", False))
            if api_enabled is None
            else bool(api_enabled)
        ),
        arq_cron=_resolve_schedule_metadata(task_obj, "arq_cron", arq_cron),
        arq_random=_resolve_schedule_metadata(task_obj, "arq_random", arq_random),
        expected_outcome=_resolve_mapping_metadata(task_obj, "expected_outcome"),
        parameters=parameters,
    )


def normalize_task_doc(task_obj: Task) -> Optional[str]:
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


def _resolve_schedule_metadata(
    task_obj: Task,
    attr_name: str,
    value: Any,
) -> dict | None:
    schedule = getattr(task_obj, attr_name, None) if value is _UNSET else value
    return deepcopy(schedule) if schedule else None


def _resolve_mapping_metadata(task_obj: Task, attr_name: str) -> dict | None:
    value = getattr(task_obj, attr_name, None)
    return deepcopy(value) if isinstance(value, dict) and value else None
