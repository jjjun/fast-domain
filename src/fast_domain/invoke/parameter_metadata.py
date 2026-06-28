from __future__ import annotations

import inspect
import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from invoke import Task

from fast_domain.invoke.metadata import TaskParameterMetadata

_MISSING: Any = object()


def extract_task_parameter_metadata(task_obj: Task) -> list[TaskParameterMetadata]:
    signature = task_obj.argspec(task_obj.body)
    signature_parameters = signature.parameters

    with _normalized_task_help_for_argument_extraction(task_obj):
        arguments = task_obj.get_arguments()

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
                kind=display_kind(argument.kind, iterable=iterable),
                required=required,
                default=json_safe_default(default),
                help=argument.help,
                positional=bool(argument.positional),
                value_optional=bool(argument.optional),
                iterable=iterable,
                incrementable=bool(argument.incrementable),
            )
        )

    return metadata


@contextmanager
def _normalized_task_help_for_argument_extraction(task_obj: Task) -> Iterator[None]:
    original_help = getattr(task_obj, "help", _MISSING)
    help_value = None if original_help is _MISSING else original_help

    task_obj.help = dict(help_value) if isinstance(help_value, dict) else {}

    try:
        yield
    finally:
        if original_help is _MISSING:
            if hasattr(task_obj, "help"):
                delattr(task_obj, "help")
        else:
            task_obj.help = original_help


def json_safe_default(value: Any) -> Any:
    if value is inspect.Signature.empty:
        return None

    try:
        return json.loads(json.dumps(value, allow_nan=False))
    except (TypeError, ValueError):
        return None


def display_kind(kind: Any, *, iterable: bool) -> str:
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
