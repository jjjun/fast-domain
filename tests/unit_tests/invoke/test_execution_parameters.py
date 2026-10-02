"""Unit tests for invoke execution parameter validation."""

from unittest.mock import Mock

import pytest
from invoke import task as invoke_task

from fast_domain.invoke.execution_parameters import (
    InvalidTaskExecutionParametersError,
    normalize_scheduled_task_parameters,
    normalize_task_execution_parameters,
)


class TestNormalizeTaskExecutionParameters:
    def test_known_parameters_are_copied_without_value_coercion(self):
        @invoke_task(iterable=["tags"])
        def sample(c, destination="/tmp", retries=0, ratio=1.5, force=False, tags=None):
            pass

        tags = ["nightly"]
        raw_parameters = {
            "destination": "/backups",
            "retries": 2,
            "ratio": 2,
            "force": True,
            "tags": tags,
        }

        normalized = normalize_task_execution_parameters(sample, raw_parameters)

        assert normalized == raw_parameters
        assert normalized is not raw_parameters
        assert normalized["tags"] is tags
        assert normalized["ratio"] == 2

    def test_unknown_parameters_raise_typed_error(self):
        @invoke_task
        def sample(c, destination="/tmp"):
            pass

        with pytest.raises(InvalidTaskExecutionParametersError) as exc_info:
            normalize_task_execution_parameters(
                sample,
                {"destination": "/backups", "extra": True},
            )

        assert exc_info.value.unknown_parameters == ["extra"]
        assert exc_info.value.allowed_parameters == ["destination"]
        assert "Unknown task execution parameter(s): extra" in str(exc_info.value)

    def test_empty_parameters_do_not_require_metadata_lookup(self):
        task = Mock()

        assert normalize_task_execution_parameters(task, {}) == {}
        task.get_arguments.assert_not_called()

    def test_omitted_parameters_normalize_to_empty_dict(self):
        assert normalize_task_execution_parameters(Mock(), None) == {}

    def test_non_mapping_parameters_raise_typed_error(self):
        with pytest.raises(InvalidTaskExecutionParametersError, match="JSON object"):
            normalize_task_execution_parameters(Mock(), ["destination"])

    def test_type_mismatches_raise_typed_error(self):
        @invoke_task
        def sample(c, destination="/tmp", retries=0, ratio=1.5, force=False):
            pass

        with pytest.raises(InvalidTaskExecutionParametersError) as exc_info:
            normalize_task_execution_parameters(
                sample,
                {
                    "destination": ["not", "a", "string"],
                    "retries": "2",
                    "ratio": True,
                    "force": "true",
                },
            )

        message = str(exc_info.value)
        assert "destination must be str, got list" in message
        assert "retries must be int, got str" in message
        assert "ratio must be float, got bool" in message
        assert "force must be bool, got str" in message

    def test_annotated_none_default_uses_annotation_for_value_validation(self):
        @invoke_task
        def sample(c, retention_days: int = None):
            pass

        normalized = normalize_task_execution_parameters(
            sample,
            {"retention_days": 30},
        )

        assert normalized == {"retention_days": 30}

    def test_nested_object_values_raise_typed_error(self):
        @invoke_task(iterable=["tags"])
        def sample(c, destination="/tmp", tags=None):
            pass

        with pytest.raises(InvalidTaskExecutionParametersError) as exc_info:
            normalize_task_execution_parameters(
                sample,
                {
                    "destination": {"path": "/backups"},
                    "tags": ["nightly", {"unsafe": True}],
                },
            )

        message = str(exc_info.value)
        assert "destination must not contain JSON object values" in message
        assert "tags must not contain JSON object values" in message

    def test_precomputed_allowed_names_still_validate_value_types(self):
        @invoke_task
        def sample(c, destination="/tmp"):
            pass

        normalized = normalize_task_execution_parameters(
            sample,
            {"destination": "/backups"},
            allowed_parameter_names={"destination"},
        )

        assert normalized == {"destination": "/backups"}


class TestNormalizeScheduledTaskParameters:
    def test_schedule_parameters_are_read_from_metadata(self):
        @invoke_task
        def sample(c, destination="/tmp"):
            pass

        normalized = normalize_scheduled_task_parameters(
            sample,
            {"minute": 0, "parameters": {"destination": "/backups"}},
            "arq_cron",
        )

        assert normalized == {"destination": "/backups"}

    def test_schedule_without_parameters_normalizes_to_empty_dict(self):
        assert (
            normalize_scheduled_task_parameters(Mock(), {"minute": 0}, "arq_cron") == {}
        )

    def test_unknown_schedule_parameters_raise_typed_error(self):
        @invoke_task
        def sample(c, destination="/tmp"):
            pass

        with pytest.raises(InvalidTaskExecutionParametersError) as exc_info:
            normalize_scheduled_task_parameters(
                sample,
                {"parameters": {"extra": True}},
                "arq_random",
            )

        assert exc_info.value.unknown_parameters == ["extra"]
        assert exc_info.value.allowed_parameters == ["destination"]

    def test_non_mapping_schedule_metadata_raises_typed_error(self):
        with pytest.raises(InvalidTaskExecutionParametersError, match="arq_cron"):
            normalize_scheduled_task_parameters(Mock(), ["parameters"], "arq_cron")

