from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from invoke import Task

from fast_domain.config import config
from fast_domain.invoke.config import DEFAULT_MAX_PARAMETER_STRING_CHARS
from fast_domain.invoke.metadata import TaskParameterMetadata
from fast_domain.invoke.parameter_metadata import extract_task_parameter_metadata


class InvalidTaskExecutionParametersError(ValueError):
    """Raised when task execution parameters do not match the API contract."""

    def __init__(
        self,
        message: str,
        *,
        unknown_parameters: list[str] | None = None,
        allowed_parameters: list[str] | None = None,
    ) -> None:
        super().__init__(message)
        self.unknown_parameters = unknown_parameters or []
        self.allowed_parameters = allowed_parameters or []


def normalize_task_execution_parameters(
    task_obj: Task,
    raw_parameters: Mapping[str, Any] | None,
    *,
    allowed_parameter_names: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Validate and copy public API task execution parameters.

    Strings, including list items, longer than
    ``config.tasks.max_parameter_string_chars`` are rejected.
    """
    if raw_parameters is None:
        return {}
    if not isinstance(raw_parameters, Mapping):
        raise InvalidTaskExecutionParametersError(
            "Task execution parameters must be a JSON object."
        )

    parameters = dict(raw_parameters)
    if not parameters:
        return {}

    parameter_metadata = _resolve_parameter_metadata(task_obj)
    allowed_names = _resolve_allowed_parameter_names(
        parameter_metadata,
        allowed_parameter_names=allowed_parameter_names,
    )
    unknown_names = [
        str(parameter_name)
        for parameter_name in parameters
        if parameter_name not in allowed_names
    ]
    if unknown_names:
        unknown_display = ", ".join(sorted(unknown_names))
        allowed_display = ", ".join(sorted(allowed_names)) or "(none)"
        raise InvalidTaskExecutionParametersError(
            (
                "Unknown task execution parameter(s): "
                f"{unknown_display}. Allowed parameter(s): {allowed_display}."
            ),
            unknown_parameters=sorted(unknown_names),
            allowed_parameters=sorted(allowed_names),
        )

    invalid_value_messages = _validate_parameter_values(parameters, parameter_metadata)
    if invalid_value_messages:
        raise InvalidTaskExecutionParametersError(
            "Invalid task execution parameter value(s): "
            + "; ".join(invalid_value_messages)
            + "."
        )

    return parameters


def normalize_scheduled_task_parameters(
    task_obj: Task,
    schedule_metadata: Mapping[str, Any] | None,
    schedule_name: str,
    *,
    allowed_parameter_names: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Validate parameters from arq schedule metadata."""
    if schedule_metadata is None:
        return {}
    if not isinstance(schedule_metadata, Mapping):
        raise InvalidTaskExecutionParametersError(
            f"{schedule_name} schedule metadata must be a JSON object."
        )
    return normalize_task_execution_parameters(
        task_obj,
        schedule_metadata.get("parameters"),
        allowed_parameter_names=allowed_parameter_names,
    )


def _resolve_parameter_metadata(task_obj: Task) -> dict[str, TaskParameterMetadata]:
    return {
        parameter.api_name: parameter
        for parameter in extract_task_parameter_metadata(task_obj)
    }


def _resolve_allowed_parameter_names(
    parameter_metadata: Mapping[str, TaskParameterMetadata],
    *,
    allowed_parameter_names: Iterable[str] | None,
) -> set[str]:
    if allowed_parameter_names is not None:
        return set(allowed_parameter_names)
    return set(parameter_metadata)


def _validate_parameter_values(
    parameters: Mapping[str, Any],
    parameter_metadata: Mapping[str, TaskParameterMetadata],
) -> list[str]:
    messages: list[str] = []
    max_string_chars = _max_parameter_string_chars()
    for parameter_name, value in parameters.items():
        if _contains_long_string(value, max_string_chars):
            messages.append(
                f"{parameter_name} must not contain strings longer than "
                f"{max_string_chars} characters"
            )
            continue

        metadata = parameter_metadata.get(parameter_name)
        if metadata is None:
            continue

        message = _validate_parameter_value(
            parameter_name,
            value,
            expected_kind=metadata.kind,
        )
        if message is not None:
            messages.append(message)

    return messages


def _validate_parameter_value(
    parameter_name: str,
    value: Any,
    *,
    expected_kind: str,
) -> str | None:
    if value is None:
        return None

    if _contains_mapping(value):
        return f"{parameter_name} must not contain JSON object values"

    if expected_kind == "str":
        valid = isinstance(value, str)
    elif expected_kind == "int":
        valid = isinstance(value, int) and not isinstance(value, bool)
    elif expected_kind == "float":
        valid = isinstance(value, (int, float)) and not isinstance(value, bool)
    elif expected_kind == "bool":
        valid = isinstance(value, bool)
    elif expected_kind == "list":
        valid = isinstance(value, list)
    else:
        return None

    if valid:
        return None

    return (
        f"{parameter_name} must be {expected_kind}, "
        f"got {_json_type_name(value)}"
    )


def _max_parameter_string_chars() -> int:
    limit = config.tasks.max_parameter_string_chars
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        return DEFAULT_MAX_PARAMETER_STRING_CHARS
    return limit


def _contains_long_string(value: Any, max_chars: int) -> bool:
    if isinstance(value, str):
        return len(value) > max_chars
    if isinstance(value, list):
        return any(_contains_long_string(item, max_chars) for item in value)
    return False


def _contains_mapping(value: Any) -> bool:
    if isinstance(value, Mapping):
        return True
    if isinstance(value, list):
        return any(_contains_mapping(item) for item in value)
    return False


def _json_type_name(value: Any) -> str:
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, str):
        return "str"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, list):
        return "list"
    if isinstance(value, Mapping):
        return "object"
    if value is None:
        return "null"
    return type(value).__name__
