from __future__ import annotations

import inspect
import json
import types
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Union, get_args, get_origin, get_type_hints

from invoke import Task

from fast_domain.invoke.metadata import TaskParameterMetadata

_MISSING: Any = object()


def extract_task_parameter_metadata(task_obj: Task) -> list[TaskParameterMetadata]:
    signature = task_obj.argspec(task_obj.body)
    signature_parameters = signature.parameters
    type_hints = _safe_get_type_hints(task_obj.body)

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
                kind=display_kind(
                    _resolve_argument_kind(
                        argument.kind,
                        parameter=parameter,
                        type_hints=type_hints,
                    ),
                    iterable=iterable,
                ),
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


def _safe_get_type_hints(body: Any) -> dict[str, Any]:
    try:
        return get_type_hints(body)
    except Exception:
        return {}


def _resolve_argument_kind(
    argument_kind: Any,
    *,
    parameter: inspect.Parameter | None,
    type_hints: dict[str, Any],
) -> Any:
    if parameter is None:
        return argument_kind

    annotation = type_hints.get(parameter.name, parameter.annotation)
    if annotation is inspect.Signature.empty:
        return argument_kind

    normalized_annotation = _normalize_annotation_kind(annotation)
    if normalized_annotation is None:
        return argument_kind

    if parameter.default in (inspect.Signature.empty, None):
        return normalized_annotation

    return argument_kind


def _normalize_annotation_kind(annotation: Any) -> Any | None:
    origin = get_origin(annotation)
    if origin in (Union, types.UnionType):
        candidates = [
            candidate
            for candidate in get_args(annotation)
            if candidate is not types.NoneType
        ]
        if len(candidates) != 1:
            return None
        return _normalize_annotation_kind(candidates[0])

    if origin in (list, tuple, set):
        return list

    if annotation in (bool, int, float, str, list, tuple, set):
        return annotation

    return None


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
