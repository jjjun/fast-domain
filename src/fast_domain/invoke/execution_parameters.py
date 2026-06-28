from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from invoke import Task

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
) -> dict[str, Any]:
    """Validate and copy public API task execution parameters."""
    if raw_parameters is None:
        return {}
    if not isinstance(raw_parameters, Mapping):
        raise InvalidTaskExecutionParametersError(
            "Task execution parameters must be a JSON object."
        )

    parameters = dict(raw_parameters)
    if not parameters:
        return {}

    allowed_names = {
        parameter.api_name for parameter in extract_task_parameter_metadata(task_obj)
    }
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

    return parameters
