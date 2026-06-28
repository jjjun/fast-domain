from invoke import task as invoke_task

from fast_domain.invoke.metadata import (
    TaskMetadata,
    TaskParameterMetadata,
    build_task_metadata,
)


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
