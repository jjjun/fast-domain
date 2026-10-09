"""TaskLogRepository の単体テスト"""

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from fast_domain.invoke.models import TaskLog, TaskStatus
from fast_domain.invoke.repository import TaskLogFilterParams, TaskLogRepository
from tests.support.invoke import seed_pattern_task_logs, seed_sample_task_logs

pytestmark = pytest.mark.usefixtures("clean_task_logs")


@pytest.fixture
def sample_task_logs(db_test):
    with db_test() as session:
        return seed_sample_task_logs(session)


@pytest.fixture
def pattern_task_logs(db_test):
    with db_test() as session:
        return seed_pattern_task_logs(session)


@pytest.fixture
def created_at_task_logs(db_test):
    start = datetime(2026, 6, 24, 0, 0, tzinfo=timezone.utc)
    end = datetime(2026, 6, 25, 0, 0, tzinfo=timezone.utc)
    rows = [
        (
            "range.before",
            TaskStatus.success.value,
            datetime(2026, 6, 23, 23, 59, tzinfo=timezone.utc),
        ),
        ("range.start", TaskStatus.success.value, start),
        (
            "range.middle",
            TaskStatus.error.value,
            datetime(2026, 6, 24, 12, 0, tzinfo=timezone.utc),
        ),
        ("range.end", TaskStatus.success.value, end),
        (
            "range.after",
            TaskStatus.error.value,
            datetime(2026, 6, 25, 0, 1, tzinfo=timezone.utc),
        ),
    ]

    with db_test() as session:
        for task_name, status, created_at in rows:
            session.add(
                TaskLog(
                    task_name=task_name,
                    status=status,
                    error_type="ValueError" if status == TaskStatus.error.value else "",
                    message=f"{task_name} seeded",
                    pid=1000,
                    created_at=created_at,
                )
            )
        session.flush()

    return {"start": start, "end": end}


def test_find_by_task_name(db_test, sample_task_logs):
    """特定タスク名のログを取得 (find() 使用)"""
    with db_test() as session:
        repo = TaskLogRepository(session=session)
        logs = repo.find(
            filters=[TaskLog.task_name == "task_a"],
            order_by=TaskLog.id.desc(),
            limit=1000
        )

        assert len(logs) == 2
        # セッション内でアクセス
        assert all(log.task_name == "task_a" for log in logs)
        # 降順（最新が先）
        assert logs[0].id > logs[1].id


def test_find_by_task_name_with_limit(db_test, sample_task_logs):
    """limit パラメータのテスト (find() 使用)"""
    with db_test() as session:
        repo = TaskLogRepository(session=session)
        logs = repo.find(
            filters=[TaskLog.task_name == "task_a"],
            order_by=TaskLog.id.desc(),
            limit=1
        )

        assert len(logs) == 1
        assert logs[0].task_name == "task_a"


def test_find_by_task_name_not_found(db_test, sample_task_logs):
    """存在しないタスク名で検索 (find() 使用)"""
    with db_test() as session:
        repo = TaskLogRepository(session=session)
        logs = repo.find(filters=[TaskLog.task_name == "nonexistent"], limit=1000)

        assert len(logs) == 0


def test_find_latest_by_task_name(db_test, sample_task_logs):
    """特定タスク名の最新ログを取得 (find_one() 使用)"""
    with db_test() as session:
        repo = TaskLogRepository(session=session)
        log = repo.find_one(
            filters=[TaskLog.task_name == "task_a"],
            order_by=TaskLog.id.desc()
        )

        assert log is not None
        assert log.task_name == "task_a"
        assert log.error_type == "ValueError"  # 最新のログ


def test_find_latest_by_task_name_not_found(db_test, sample_task_logs):
    """存在しないタスク名で最新ログを検索 (find_one() 使用)"""
    with db_test() as session:
        repo = TaskLogRepository(session=session)
        log = repo.find_one(filters=[TaskLog.task_name == "nonexistent"])

        assert log is None


def test_find_running_tasks(db_test, sample_task_logs):
    """実行中のタスクを取得"""
    with db_test() as session:
        repo = TaskLogRepository(session=session)
        logs = repo.find(filters=[
            TaskLog.status.in_([TaskStatus.queued.value, TaskStatus.running.value])
        ], limit=1000)

        assert len(logs) == 1
        # セッション内でアクセス
        assert logs[0].task_name == "task_b"
        assert logs[0].status == TaskStatus.running.value


def test_find_error_logs(db_test, sample_task_logs):
    """エラーログのみ取得 (find() 使用)"""
    with db_test() as session:
        repo = TaskLogRepository(session=session)
        logs = repo.find(
            filters=[TaskLog.error_type != ""],
            order_by=TaskLog.id.desc(),
            limit=1000
        )

        assert len(logs) == 2
        # セッション内でアクセス
        assert all(log.error_type is not None for log in logs)
        # エラータイプを確認
        error_types = {log.error_type for log in logs}
        assert error_types == {"ValueError", "RuntimeError"}


def test_find_error_logs_with_limit(db_test, sample_task_logs):
    """エラーログの limit テスト (find() 使用)"""
    with db_test() as session:
        repo = TaskLogRepository(session=session)
        logs = repo.find(
            filters=[TaskLog.error_type != ""],
            order_by=TaskLog.id.desc(),
            limit=1
        )

        assert len(logs) == 1
        assert logs[0].error_type != ""


def test_error_only_filter_includes_status_error_without_error_type(
    db_test,
):
    with db_test() as session:
        status_only = TaskLog(
            task_name="status_only_error",
            status=TaskStatus.error.value,
            error_type="",
            message="",
            pid=1000,
        )
        success = TaskLog(
            task_name="status_only_error",
            status=TaskStatus.success.value,
            error_type="",
            message="",
            pid=1000,
        )
        session.add_all([status_only, success])
        session.flush()
        status_only_id = status_only.id

        repo = TaskLogRepository(session=session)
        params = TaskLogFilterParams(
            task_name="status_only_error",
            error_only=True,
        )

        logs = repo.find(params=params, limit=1000)

        assert [log.id for log in logs] == [status_only_id]
        assert logs[0].to_dict()["has_error"] is True


def test_get_active_by_resource_key_matches_exact_json_array_members(
    db_test,
):
    with db_test() as session:
        single_match = TaskLog(
            task_name="single_match",
            status=TaskStatus.running.value,
            resource_keys=["a"],
        )
        multiple_keys_match = TaskLog(
            task_name="multiple_keys_match",
            status=TaskStatus.queued.value,
            resource_keys=["other", "a"],
        )
        substring_does_not_match = TaskLog(
            task_name="substring_does_not_match",
            status=TaskStatus.running.value,
            resource_keys=["ab"],
        )
        inactive_match_does_not_match = TaskLog(
            task_name="inactive_match_does_not_match",
            status=TaskStatus.success.value,
            resource_keys=["a"],
        )
        session.add_all(
            [
                single_match,
                multiple_keys_match,
                substring_does_not_match,
                inactive_match_does_not_match,
            ]
        )
        session.flush()

        repo = TaskLogRepository(session=session)

        assert [
            log.id for log in repo.get_active_by_resource_key("a")
        ] == [multiple_keys_match.id, single_match.id]
        assert repo.get_active_by_resource_key("missing") == []


def test_to_dict_has_error_excludes_cancellation_marked_log(
    db_test,
):
    with db_test() as session:
        cancelled = TaskLog(
            task_name="cancelled_task",
            status=TaskStatus.error.value,
            error_type="CancelledError",
            message="",
            pid=1000,
            option_json={"cancellation": {"cancelled": True, "timed_out": False}},
        )
        genuine_error = TaskLog(
            task_name="cancelled_task",
            status=TaskStatus.error.value,
            error_type="ValueError",
            message="",
            pid=1000,
        )
        session.add_all([cancelled, genuine_error])
        session.flush()

        assert cancelled.to_dict()["has_error"] is False
        assert genuine_error.to_dict()["has_error"] is True


def test_task_name_wildcard_pattern_matches_whole_name(db_test, pattern_task_logs):
    with db_test() as session:
        repo = TaskLogRepository(session=session)
        params = TaskLogFilterParams(
            exclude_task_name_patterns=["zoo-media.*"],
        )

        logs = repo.find(params=params, order_by=TaskLog.id.asc(), limit=1000)

        assert [log.task_name for log in logs] == [
            "prefix-zoo-media.collect",
            "zoo-media",
            "other.task",
        ]


def test_task_name_exact_and_pattern_exclusions_combine(db_test, pattern_task_logs):
    with db_test() as session:
        repo = TaskLogRepository(session=session)
        params = TaskLogFilterParams(
            exclude_task_names=["other.task"],
            exclude_task_name_patterns=["zoo-media.*"],
        )

        logs = repo.find(params=params, order_by=TaskLog.id.asc(), limit=1000)

        assert [log.task_name for log in logs] == [
            "prefix-zoo-media.collect",
            "zoo-media",
        ]


def test_created_at_from_includes_lower_bound(db_test, created_at_task_logs):
    with db_test() as session:
        repo = TaskLogRepository(session=session)
        params = TaskLogFilterParams(
            created_at_from=created_at_task_logs["start"],
        )

        logs = repo.find(params=params, order_by=TaskLog.created_at.asc(), limit=1000)

        assert [log.task_name for log in logs] == [
            "range.start",
            "range.middle",
            "range.end",
            "range.after",
        ]


def test_created_at_to_excludes_upper_bound(db_test, created_at_task_logs):
    with db_test() as session:
        repo = TaskLogRepository(session=session)
        params = TaskLogFilterParams(
            created_at_to=created_at_task_logs["end"],
        )

        logs = repo.find(params=params, order_by=TaskLog.created_at.asc(), limit=1000)

        assert [log.task_name for log in logs] == [
            "range.before",
            "range.start",
            "range.middle",
        ]


def test_created_at_range_is_half_open(db_test, created_at_task_logs):
    with db_test() as session:
        repo = TaskLogRepository(session=session)
        params = TaskLogFilterParams(
            created_at_from=created_at_task_logs["start"],
            created_at_to=created_at_task_logs["end"],
        )

        logs = repo.find(params=params, order_by=TaskLog.created_at.asc(), limit=1000)

        assert [log.task_name for log in logs] == [
            "range.start",
            "range.middle",
        ]


def test_created_at_range_combines_with_status_filter(
    db_test,
    created_at_task_logs,
):
    with db_test() as session:
        repo = TaskLogRepository(session=session)
        params = TaskLogFilterParams(
            status=TaskStatus.error.value,
            created_at_from=created_at_task_logs["start"],
            created_at_to=created_at_task_logs["end"],
        )

        logs = repo.find(params=params, order_by=TaskLog.created_at.asc(), limit=1000)

        assert [log.task_name for log in logs] == ["range.middle"]


def test_task_name_wildcard_to_like_escapes_sql_wildcards():
    assert (
        TaskLogRepository._task_name_wildcard_to_like("zoo-media.*")
        == "zoo-media.%"
    )
    assert (
        TaskLogRepository._task_name_wildcard_to_like("literal_%")
        == "literal\\_\\%"
    )


@pytest.mark.parametrize(
    "filter_values",
    [
        {"exclude_task_names": ["x" * 300]},
        {"exclude_task_name_patterns": ["x" * 300]},
        {"exclude_task_name_patterns": ["*" * 9]},
        {"exclude_task_names": ["task"] * 101},
    ],
)
def test_task_log_exclusion_filters_enforce_value_bounds(filter_values):
    with pytest.raises(ValidationError):
        TaskLogFilterParams(**filter_values)


def test_repository_pattern_a(db_test):
    """Pattern B（__init__ あり）の動作確認"""
    with db_test() as session:
        # __init__ で model を指定
        repo = TaskLogRepository(session=session)

        # 基本的な find が動作するか確認
        logs = repo.find(limit=1000)
        assert isinstance(logs, list)
