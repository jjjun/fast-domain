from unittest.mock import patch

from fast_domain.invoke.service import CronTaskMetadata
from fast_domain.invoke.tasks.tasks import list_cron


def test_list_cron_returns_structured_result_and_prints_summary(capsys):
    cron_tasks = [
        CronTaskMetadata(
            name="task-logs.cleanup-task-logs",
            doc="Cleanup task logs.",
            track=True,
            api_enabled=False,
            arq_cron={"hour": 12, "minute": 6},
        ),
        CronTaskMetadata(
            name="assets.purge-assets",
            doc="Purge assets.",
            track=True,
            api_enabled=True,
            arq_cron={"hour": 12, "minute": 4},
        ),
    ]

    with patch(
        "fast_domain.invoke.tasks.tasks.fast_domain_config.get_arq_task_packages",
        return_value=["fast_domain.assets.tasks", "fast_domain.invoke.tasks"],
    ), patch(
        "fast_domain.invoke.tasks.tasks.get_cron_configured_tasks",
        return_value=cron_tasks,
    ):
        result = list_cron.body(None)

    captured = capsys.readouterr()
    assert "Resolved arq task packages" in captured.out
    assert "Found 2 cron-configured task(s)." in captured.out
    assert "time  | task" in captured.out
    assert "12:04 | assets.purge-assets" in captured.out
    assert "12:06 | task-logs.cleanup-task-logs" in captured.out
    assert captured.out.index("12:04 | assets.purge-assets") < captured.out.index(
        "12:06 | task-logs.cleanup-task-logs"
    )
    assert "track=True" not in captured.out
    assert "api_enabled=True" not in captured.out
    assert result["count"] == 2
    assert result["tasks"][0]["name"] == "assets.purge-assets"


def test_list_cron_formats_minute_only_schedule(capsys):
    cron_tasks = [
        CronTaskMetadata(
            name="assets.verify-failed-assets",
            doc="Verify failed assets.",
            track=True,
            api_enabled=False,
            arq_cron={"minute": 0},
        ),
    ]

    with patch(
        "fast_domain.invoke.tasks.tasks.fast_domain_config.get_arq_task_packages",
        return_value=["fast_domain.assets.tasks"],
    ), patch(
        "fast_domain.invoke.tasks.tasks.get_cron_configured_tasks",
        return_value=cron_tasks,
    ):
        list_cron.body(None)

    captured = capsys.readouterr()
    assert "every hour at :00 | assets.verify-failed-assets" in captured.out


def test_list_cron_formats_multiple_hours_schedule(capsys):
    cron_tasks = [
        CronTaskMetadata(
            name="assets.verify-failed-assets",
            doc="Verify failed assets.",
            track=True,
            api_enabled=False,
            arq_cron={"hour": {0, 6, 12, 18}, "minute": 0},
        ),
    ]

    with patch(
        "fast_domain.invoke.tasks.tasks.fast_domain_config.get_arq_task_packages",
        return_value=["fast_domain.assets.tasks"],
    ), patch(
        "fast_domain.invoke.tasks.tasks.get_cron_configured_tasks",
        return_value=cron_tasks,
    ):
        list_cron.body(None)

    captured = capsys.readouterr()
    assert "00:00, 06:00, 12:00, 18:00 | assets.verify-failed-assets" in captured.out


def test_list_cron_places_every_hour_entries_after_fixed_times(capsys):
    cron_tasks = [
        CronTaskMetadata(
            name="assets.verify-failed-assets",
            doc="Verify failed assets.",
            track=True,
            api_enabled=False,
            arq_cron={"hour": {0, 6, 12, 18}, "minute": 0},
        ),
        CronTaskMetadata(
            name="repom.backup",
            doc="Backup DB.",
            track=True,
            api_enabled=False,
            arq_cron={"hour": 12, "minute": 0},
        ),
        CronTaskMetadata(
            name="assets.verify-stale-assets",
            doc="Verify stale assets.",
            track=True,
            api_enabled=False,
            arq_cron={"hour": 3, "minute": 30},
        ),
    ]

    with patch(
        "fast_domain.invoke.tasks.tasks.fast_domain_config.get_arq_task_packages",
        return_value=["fast_domain.assets.tasks", "fast_domain.tasks"],
    ), patch(
        "fast_domain.invoke.tasks.tasks.get_cron_configured_tasks",
        return_value=cron_tasks,
    ):
        result = list_cron.body(None)

    captured = capsys.readouterr()
    lines = [line.strip() for line in captured.out.splitlines()]
    stale_index = next(i for i, line in enumerate(lines) if "03:30" in line and "assets.verify-stale-assets" in line)
    failed_index = next(
        i
        for i, line in enumerate(lines)
        if "00:00, 06:00, 12:00, 18:00" in line and "assets.verify-failed-assets" in line
    )
    backup_index = next(i for i, line in enumerate(lines) if "12:00" in line and "repom.backup" in line)
    assert failed_index < stale_index < backup_index
    assert [task["name"] for task in result["tasks"]] == [
        "assets.verify-failed-assets",
        "assets.verify-stale-assets",
        "repom.backup",
    ]


def test_list_cron_handles_empty_result(capsys):
    with patch(
        "fast_domain.invoke.tasks.tasks.fast_domain_config.get_arq_task_packages",
        return_value=["fast_domain.invoke.tasks"],
    ), patch(
        "fast_domain.invoke.tasks.tasks.get_cron_configured_tasks",
        return_value=[],
    ):
        result = list_cron.body(None)

    captured = capsys.readouterr()
    assert "Found 0 cron-configured task(s)." in captured.out
    assert result == {
        "task_packages": ["fast_domain.invoke.tasks"],
        "count": 0,
        "tasks": [],
    }
