from __future__ import annotations

import inspect
import json
from typing import Any

from invoke import Task

from fast_domain.invoke.metadata import TaskParameterMetadata


def extract_task_parameter_metadata(task_obj: Task) -> list[TaskParameterMetadata]:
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
