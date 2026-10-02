from invoke import task as invoke_task

from fast_domain.invoke.metadata import (
    TaskMetadata,
    TaskParameterMetadata,
    build_task_metadata,
)
from fast_domain.invoke.parameter_metadata import extract_task_parameter_metadata


def test_build_task_metadata_includes_parameters_by_default():
    @invoke_task
    def backup(c, destination="/tmp/backup"):
        """Backup database."""

    backup.api_enabled = True
    backup.should_track = True

    assert build_task_metadata("backup", backup) == TaskMetadata(
        name="backup",
        doc="Backup database.",
        track=True,
        api_enabled=True,
        parameters=[
            TaskParameterMetadata(
                api_name="destination",
                cli_names=["destination", "d"],
                kind="str",
                required=False,
                default="/tmp/backup",
            )
        ],
    )


def test_build_task_metadata_can_omit_parameters_for_cron_metadata():
    @invoke_task
    def cleanup(c, retention_days=30):
        """Clean old rows."""

    cleanup.api_enabled = True
    cleanup.should_track = True
    cleanup.arq_cron = {"hour": 12, "minute": 6}

    metadata = build_task_metadata(
        "tasks.cleanup",
        cleanup,
        include_parameters=False,
    )

    assert metadata == TaskMetadata(
        name="tasks.cleanup",
        doc="Clean old rows.",
        track=True,
        api_enabled=True,
        arq_cron={"hour": 12, "minute": 6},
    )
    assert metadata.parameters == []


def test_build_task_metadata_includes_expected_outcome_copy():
    expected_outcome = {"max_duration_sec": 30}

    @invoke_task
    def sync(c):
        pass

    sync.expected_outcome = expected_outcome

    metadata = build_task_metadata("sync", sync)

    assert metadata.expected_outcome == {"max_duration_sec": 30}
    payload = metadata.to_dict()
    assert payload["expected_outcome"] == {"max_duration_sec": 30}
    assert payload["expected_outcome"] is not expected_outcome


def test_extract_task_parameter_metadata_restores_dict_help():
    help_value = {"display_name": "Optional display name"}

    @invoke_task(help=help_value)
    def create_admin(c, display_name=None):
        pass

    original_help = create_admin.help

    metadata = extract_task_parameter_metadata(create_admin)

    assert create_admin.help is original_help
    assert create_admin.help == {"display_name": "Optional display name"}
    assert metadata == [
        TaskParameterMetadata(
            api_name="display_name",
            cli_names=["display-name", "d"],
            kind="str",
            required=False,
            default=None,
            help="Optional display name",
        )
    ]


def test_extract_task_parameter_metadata_restores_string_help():
    @invoke_task
    def sample(c, value=1):
        pass

    sample.help = "Task level help"

    metadata = extract_task_parameter_metadata(sample)

    assert sample.help == "Task level help"
    assert metadata == [
        TaskParameterMetadata(
            api_name="value",
            cli_names=["value", "v"],
            kind="int",
            required=False,
            default=1,
        )
    ]


def test_extract_task_parameter_metadata_uses_standard_annotations_for_none_defaults():
    @invoke_task
    def sample(c, retention_days: int = None, enabled: bool = None):
        pass

    metadata = extract_task_parameter_metadata(sample)

    assert metadata == [
        TaskParameterMetadata(
            api_name="retention_days",
            cli_names=["retention-days", "r"],
            kind="int",
            required=False,
            default=None,
        ),
        TaskParameterMetadata(
            api_name="enabled",
            cli_names=["enabled", "e"],
            kind="bool",
            required=False,
            default=None,
        ),
    ]


def test_extract_task_parameter_metadata_uses_standard_annotations_for_required_args():
    @invoke_task
    def sample(c, retention_days: int):
        pass

    metadata = extract_task_parameter_metadata(sample)

    assert metadata == [
        TaskParameterMetadata(
            api_name="retention_days",
            cli_names=["retention-days", "r"],
            kind="int",
            required=True,
            default=None,
            positional=True,
        )
    ]


def test_extract_task_parameter_metadata_restores_missing_help_attribute():
    @invoke_task
    def sample(c, value=1):
        pass

    delattr(sample, "help")

    metadata = extract_task_parameter_metadata(sample)

    assert not hasattr(sample, "help")
    assert metadata == [
        TaskParameterMetadata(
            api_name="value",
            cli_names=["value", "v"],
            kind="int",
            required=False,
            default=1,
        )
    ]


class TestTaskMetadata:
    def test_task_metadata_to_dict(self):
        metadata = TaskMetadata(
            name="backup",
            doc="Backup database",
            track=True,
            api_enabled=True,
        )

        assert metadata.to_dict() == {
            "name": "backup",
            "doc": "Backup database",
            "track": True,
            "api_enabled": True,
            "is_running": False,
            "parameters": [],
        }
