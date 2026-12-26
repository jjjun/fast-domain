"""Unit tests for TaskLogManager"""

import asyncio
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from threading import Event, Lock
from typing import Dict, Optional
from unittest.mock import MagicMock, patch

import pytest
from repom.database import get_reusable_sync_transaction
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

import fast_domain.invoke.duplicate_guard as duplicate_guard
from fast_domain.config import config
from fast_domain.invoke.manager import (
    CANCEL_DELIVERY_LAG_OPTION_KEY,
    DEFAULT_MAX_STORED_MESSAGE_CHARS,
    TaskAlreadyRunningError,
    TaskLogManager,
)
from fast_domain.invoke.models import TaskLog, TaskStatus
from fast_domain.invoke.result_sanitization import (
    MESSAGE_TRUNCATED_MARKER,
    sanitize_task_message,
)
from fast_domain.invoke.subprocess_runner import mark_task_log_cancelled
from fast_domain.invoke.tracking import execute_with_task_log
from fast_domain.redaction import MAX_STORED_TRACEBACK_CHARS
from tests.support.invoke import (
    get_latest_task_log,
    get_task_logs_count,
    make_manager,
)


def _get_task_log_datetimes(task_log_id: int) -> Dict[str, Optional[datetime]]:
    """Get started_at / finished_at from TaskLog by id"""
    with get_reusable_sync_transaction() as session:
        log = session.query(TaskLog).filter_by(id=task_log_id).first()
        if log is None:
            return {}
        return {
            "started_at": log.started_at,
            "finished_at": log.finished_at,
        }


def _get_task_log_create_time(task_log_id: int) -> float:
    with get_reusable_sync_transaction() as session:
        log = session.get(TaskLog, task_log_id)
        return log.option_json["pid_create_time"]


pytestmark = pytest.mark.usefixtures("clean_task_logs")

class TestTaskLogDatetimeTimezone:
    """started_at / finished_at がタイムゾーン対応型で定義されていることを確認"""

    def test_started_at_column_has_timezone_true(self):
        """`started_at` カラムが DateTime(timezone=True) で定義されていること"""
        col = TaskLog.__table__.c.started_at
        assert col.type.impl.timezone is True, (
            "started_at は DateTime(timezone=True) であること"
        )

    def test_finished_at_column_has_timezone_true(self):
        """`finished_at` カラムが DateTime(timezone=True) で定義されていること"""
        col = TaskLog.__table__.c.finished_at
        assert col.type.impl.timezone is True, (
            "finished_at は DateTime(timezone=True) であること"
        )

    def test_manager_create_sets_started_at_to_utc_aware_datetime(self):
        """manager.create() が started_at に UTC aware datetime を書き込むこと"""

        manager = make_manager()

        before = datetime.now(timezone.utc)
        task_log_id = manager.create("test_task")
        after = datetime.now(timezone.utc)

        datetimes = _get_task_log_datetimes(task_log_id)
        started_at = datetimes["started_at"]
        assert started_at is not None

        # naive datetime を UTC として補完した上で範囲チェック
        if started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=timezone.utc)
        assert before <= started_at <= after, (
            "started_at が実行前後の UTC 範囲に収まること"
        )

    def test_manager_finalize_sets_finished_at_to_utc_aware_datetime(self):
        """manager.finalize() が finished_at に UTC aware datetime を書き込むこと"""

        manager = make_manager()

        task_log_id = manager.create("test_task")

        before = datetime.now(timezone.utc)
        manager.finalize(task_log_id)
        after = datetime.now(timezone.utc)

        datetimes = _get_task_log_datetimes(task_log_id)
        finished_at = datetimes["finished_at"]
        assert finished_at is not None

        if finished_at.tzinfo is None:
            finished_at = finished_at.replace(tzinfo=timezone.utc)
        assert before <= finished_at <= after, (
            "finished_at が実行前後の UTC 範囲に収まること"
        )


class TestTaskLogManagerCreate:
    """Test TaskLogManager.create() method"""

    def test_create_basic(self):
        """Create a basic TaskLog"""

        manager = make_manager()

        task_log_id = manager.create("test_task")

        assert isinstance(task_log_id, int)
        assert task_log_id > 0

        log = get_latest_task_log()
        assert log["task_name"] == "test_task"
        assert log["status"] == TaskStatus.running.value
        assert log["error_type"] == ""

    def test_create_propagates_operational_error_without_retry_or_ddl(
        self, monkeypatch
    ):
        manager = make_manager()
        operational_error = OperationalError(
            "INSERT INTO task_logs", {}, Exception("database is locked")
        )
        create_once = MagicMock(side_effect=operational_error)
        create_table = MagicMock()
        monkeypatch.setattr(manager, "_create_once", create_once)
        monkeypatch.setattr(TaskLog.__table__, "create", create_table)

        with pytest.raises(OperationalError) as raised:
            manager.create("test_task")

        assert raised.value is operational_error
        create_once.assert_called_once()
        create_table.assert_not_called()

    def test_create_duplicate_check_disabled(self):
        """Create should not check for duplicates when check_duplicate=False"""

        # Disabled
        manager = make_manager(check_duplicate=False)

        # Create first task
        manager.create("test_task")
        # Create second task with same name (should not raise)
        manager.create("test_task")

        assert get_task_logs_count() == 2

    @patch("fast_domain.invoke.manager.psutil")
    def test_create_blocks_another_task_using_the_same_resource(self, mock_psutil):
        mock_process = MagicMock()
        mock_process.is_running.return_value = True
        mock_psutil.Process.return_value = mock_process
        mock_psutil.NoSuchProcess = ProcessLookupError

        manager = make_manager()

        task_log_id = manager.create("login", resource_keys=("browser-profile",))
        mock_process.create_time.return_value = _get_task_log_create_time(task_log_id)

        with pytest.raises(TaskAlreadyRunningError, match="Resource 'browser-profile'"):
            manager.create("crawl", resource_keys=("browser-profile",))

    @patch("fast_domain.invoke.manager.psutil")
    def test_create_releases_stale_resource_holder(self, mock_psutil):
        mock_psutil.Process.side_effect = ProcessLookupError
        mock_psutil.NoSuchProcess = ProcessLookupError

        manager = make_manager()

        old_id = manager.create("login", resource_keys=("browser-profile",))
        new_id = manager.create("crawl", resource_keys=("browser-profile",))

        with get_reusable_sync_transaction() as session:
            old_log = session.query(TaskLog).filter_by(id=old_id).one()
            new_log = session.query(TaskLog).filter_by(id=new_id).one()
            assert old_log.status == TaskStatus.error.value
            assert new_log.resource_keys == ["browser-profile"]

    def test_create_duplicate_check_enabled_same_task_completes(self):
        """Create allows same task after the previous log is finalized"""

        manager = make_manager(check_duplicate=True)

        # Create first task and finalize it
        task_log_id = manager.create("test_task")
        manager.finalize(task_log_id)

        # Create second task with same name (should work because first is finalized)
        task_log_id2 = manager.create("test_task")

        assert task_log_id != task_log_id2
        assert get_task_logs_count() == 2

        # Verify first one is not running
        with get_reusable_sync_transaction() as session:
            log1 = session.query(TaskLog).filter_by(id=task_log_id).first()
            assert log1.status == TaskStatus.success.value

    @patch("fast_domain.invoke.manager.psutil")
    def test_create_duplicate_check_enabled_running_with_psutil(self, mock_psutil):
        """Create should raise if task is already running (with psutil)"""

        # Mock psutil to return a running process
        mock_process = MagicMock()
        mock_process.is_running.return_value = True
        mock_psutil.Process.return_value = mock_process
        mock_psutil.NoSuchProcess = ProcessLookupError

        manager = make_manager(check_duplicate=True)

        # Create first task
        task_log_id = manager.create("test_task")
        mock_process.create_time.return_value = _get_task_log_create_time(task_log_id)

        # Try to create second task (should raise)
        with pytest.raises(TaskAlreadyRunningError):
            manager.create("test_task")

    @patch("fast_domain.invoke.manager.psutil", None)
    def test_create_duplicate_check_enabled_no_psutil_block_true(self):
        """Create should raise when psutil not available and block_without_psutil=True"""

        # Should block
        manager = make_manager(check_duplicate=True)

        # Create first task
        manager.create("test_task")

        # Try to create second task (should raise because psutil not available)
        with pytest.raises(TaskAlreadyRunningError):
            manager.create("test_task")

    @patch("fast_domain.invoke.manager.psutil", None)
    def test_create_duplicate_check_enabled_no_psutil_block_false(self, caplog):
        """Create should warn but succeed when psutil not available and block_without_psutil=False"""

        # Should not block
        manager = make_manager(check_duplicate=True, block_without_psutil=False)

        # Create first task
        manager.create("test_task")

        # Create second task (should warn but succeed)
        task_log_id2 = manager.create("test_task")

        assert isinstance(task_log_id2, int)
        assert get_task_logs_count() == 2

    @patch("fast_domain.invoke.manager.psutil")
    def test_create_duplicate_check_blocks_active_log_without_pid_or_arq_job_id(
        self, mock_psutil
    ):
        """Create should block active logs whose owner cannot be verified."""

        with get_reusable_sync_transaction() as session:
            session.add(
                TaskLog(
                    task_name="orphaned_task",
                    status=TaskStatus.running.value,
                    error_type="",
                    message="",
                    pid=0,
                    arq_job_id=None,
                )
            )

        manager = make_manager(check_duplicate=True)

        with pytest.raises(TaskAlreadyRunningError, match="no pid or arq_job_id"):
            manager.create("orphaned_task")

        assert mock_psutil.Process.call_count == 0
        assert get_task_logs_count() == 1

    @pytest.mark.parametrize(
        ("pid", "arq_status"),
        [
            pytest.param(0, "not_found", id="missing-pid"),
            pytest.param(4_000_000, "complete", id="completed-job"),
            pytest.param(4_000_000, "not_found", id="dead-pid"),
        ],
    )
    def test_create_finalizes_stale_arq_log_and_creates_new(
        self,
        monkeypatch,
        pid,
        arq_status,
    ):
        with get_reusable_sync_transaction() as session:
            session.add(
                TaskLog(
                    task_name="arq_task",
                    status=TaskStatus.running.value,
                    error_type="",
                    message="",
                    pid=pid,
                    arq_job_id="stale-job",
                )
            )

        monkeypatch.setattr(
            "fast_domain.invoke.manager.get_arq_job_statuses",
            lambda arq_job_ids: {arq_job_id: arq_status for arq_job_id in arq_job_ids},
        )
        process = MagicMock(side_effect=ProcessLookupError)
        monkeypatch.setattr("fast_domain.invoke.manager.psutil.Process", process)

        manager = make_manager(check_duplicate=True)

        new_task_log_id = manager.create("arq_task", status=TaskStatus.queued.value)

        process.assert_called_once()
        assert process.call_args.args[0] != pid
        assert get_task_logs_count() == 2
        with get_reusable_sync_transaction() as session:
            old_log = session.query(TaskLog).filter_by(arq_job_id="stale-job").one()
            new_log = session.query(TaskLog).filter_by(id=new_task_log_id).one()

            assert old_log.status == TaskStatus.error.value
            assert old_log.finished_at is not None
            assert old_log.error_type == "StaleArqJob"
            assert new_log.status == TaskStatus.queued.value

    @patch("fast_domain.invoke.manager.psutil")
    def test_create_duplicate_check_finalizes_stale_process_log_and_creates_new(
        self,
        mock_psutil,
    ):
        """A missing process should not permanently block a new task."""

        with get_reusable_sync_transaction() as session:
            session.add(
                TaskLog(
                    task_name="stale_process_task",
                    status=TaskStatus.running.value,
                    error_type="",
                    message="",
                    pid=12345,
                    arq_job_id=None,
                )
            )

        mock_psutil.Process.side_effect = ProcessLookupError
        mock_psutil.NoSuchProcess = ProcessLookupError

        manager = make_manager(check_duplicate=True)

        new_task_log_id = manager.create("stale_process_task")

        assert get_task_logs_count() == 2
        with get_reusable_sync_transaction() as session:
            old_log = session.query(TaskLog).filter_by(pid=12345).one()
            new_log = session.query(TaskLog).filter_by(id=new_task_log_id).one()

            assert old_log.status == TaskStatus.error.value
            assert old_log.finished_at is not None
            assert old_log.error_type == "StaleTaskProcess"
            assert "stale_process_task" in old_log.message
            assert "12345" in old_log.message
            assert new_log.status == TaskStatus.running.value

    def test_create_duplicate_check_finalizes_reused_pid_and_creates_new(
        self, monkeypatch
    ):
        with get_reusable_sync_transaction() as session:
            session.add(
                TaskLog(
                    task_name="reused_pid_task",
                    status=TaskStatus.running.value,
                    error_type="",
                    message="",
                    pid=12345,
                    option_json={"pid_create_time": 100.0},
                )
            )

        process = MagicMock()
        process.create_time.return_value = 200.0
        process.is_running.return_value = True
        monkeypatch.setattr(
            "fast_domain.invoke.manager.psutil.Process", lambda pid: process
        )
        manager = make_manager(check_duplicate=True)

        new_task_log_id = manager.create("reused_pid_task")

        with get_reusable_sync_transaction() as session:
            old_log = session.query(TaskLog).filter_by(pid=12345).one()
            new_log = session.get(TaskLog, new_task_log_id)
            assert old_log.status == TaskStatus.error.value
            assert old_log.error_type == "StaleTaskProcess"
            assert new_log.status == TaskStatus.running.value

    def test_create_duplicate_check_keeps_matching_pid_identity_active(
        self, monkeypatch
    ):
        with get_reusable_sync_transaction() as session:
            session.add(
                TaskLog(
                    task_name="matching_pid_task",
                    status=TaskStatus.running.value,
                    error_type="",
                    message="",
                    pid=12345,
                    option_json={"pid_create_time": 100.0},
                )
            )

        process = MagicMock()
        process.create_time.return_value = 100.0
        process.is_running.return_value = True
        monkeypatch.setattr(
            "fast_domain.invoke.manager.psutil.Process", lambda pid: process
        )
        manager = make_manager(check_duplicate=True)

        with pytest.raises(TaskAlreadyRunningError, match="PID: 12345"):
            manager.create("matching_pid_task")

        assert get_task_logs_count() == 1


    @pytest.mark.parametrize(
        "arq_status",
        ["queued", "in_progress", "deferred"],
        ids=["queued", "in-progress", "deferred"],
    )
    @pytest.mark.parametrize("use_resource_guard", [False, True], ids=["task", "resource"])
    @pytest.mark.parametrize("pid", [0, 4_000_000], ids=["missing-pid", "dead-pid"])
    def test_create_uses_arq_status_to_determine_task_liveness(
        self,
        monkeypatch,
        arq_status,
        use_resource_guard,
        pid,
    ):
        """An arq job status remains authoritative when the recorded PID is dead."""
        resource_keys = ["shared-resource"] if use_resource_guard else []

        with get_reusable_sync_transaction() as session:
            session.add(
                TaskLog(
                    task_name="arq_task",
                    status=TaskStatus.queued.value,
                    error_type="",
                    message="",
                    pid=pid,
                    arq_job_id="active-job",
                    resource_keys=resource_keys,
                )
            )

        monkeypatch.setattr(
            "fast_domain.invoke.manager.get_arq_job_statuses",
            lambda arq_job_ids: {arq_job_id: arq_status for arq_job_id in arq_job_ids},
        )
        process = MagicMock(side_effect=ProcessLookupError)
        monkeypatch.setattr("fast_domain.invoke.manager.psutil.Process", process)
        manager = make_manager(check_duplicate=not use_resource_guard)

        with pytest.raises(TaskAlreadyRunningError, match="active-job"):
            manager.create(
                "replacement_task" if use_resource_guard else "arq_task",
                resource_keys=("shared-resource",) if use_resource_guard else (),
            )

        process.assert_not_called()
        assert get_task_logs_count() == 1
        with get_reusable_sync_transaction() as session:
            log = session.query(TaskLog).filter_by(arq_job_id="active-job").one()
            assert log.status == TaskStatus.queued.value
            assert log.finished_at is None

    def test_create_keeps_arq_log_active_when_redis_status_is_unavailable(self, monkeypatch):
        """A failed Redis status lookup must not stale an arq TaskLog."""

        with get_reusable_sync_transaction() as session:
            session.add(
                TaskLog(
                    task_name="arq_task",
                    status=TaskStatus.running.value,
                    error_type="",
                    message="",
                    pid=4_000_000,
                    arq_job_id="unavailable-job",
                )
            )

        monkeypatch.setattr(
            "fast_domain.invoke.manager.get_arq_job_statuses",
            lambda arq_job_ids: {arq_job_id: None for arq_job_id in arq_job_ids},
        )
        process = MagicMock(side_effect=ProcessLookupError)
        monkeypatch.setattr("fast_domain.invoke.manager.psutil.Process", process)
        manager = make_manager(check_duplicate=True)

        with pytest.raises(TaskAlreadyRunningError, match="unavailable-job"):
            manager.create("arq_task")

        process.assert_not_called()
        assert get_task_logs_count() == 1
        with get_reusable_sync_transaction() as session:
            log = session.query(TaskLog).filter_by(arq_job_id="unavailable-job").one()
            assert log.status == TaskStatus.running.value
            assert log.finished_at is None

    def test_concurrent_create_allows_only_one_active_duplicate(
        self,
        monkeypatch,
        tmp_path,
    ):
        """Concurrent create calls for one task should serialize check and insert."""
        engine = create_engine(
            f"sqlite:///{tmp_path / 'tasklog.db'}",
            connect_args={"check_same_thread": False},
        )
        TaskLog.__table__.create(bind=engine)
        session_factory = sessionmaker(bind=engine, expire_on_commit=False)

        @contextmanager
        def session_scope():
            session = session_factory()
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

        monkeypatch.setattr(
            TaskLogManager,
            "_get_db_session",
            staticmethod(session_scope),
        )

        manager = make_manager(check_duplicate=True)
        start = Event()

        def create_racing_task():
            start.wait(timeout=5)
            try:
                return ("success", manager.create("racing_task"))
            except TaskAlreadyRunningError as exc:
                return ("error", str(exc))

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(create_racing_task) for _ in range(2)]
            start.set()
            results = [future.result(timeout=5) for future in futures]

        statuses = sorted(result[0] for result in results)
        assert statuses == ["error", "success"]

        with session_scope() as session:
            logs = session.query(TaskLog).filter_by(task_name="racing_task").all()
            log_statuses = [log.status for log in logs]

        assert len(logs) == 1
        assert log_statuses == [TaskStatus.running.value]

    @pytest.mark.parametrize("guard_kind", ["task", "resource"], ids=["task", "resource"])
    def test_concurrent_create_holds_duplicate_guard_through_commit(
        self,
        monkeypatch,
        tmp_path,
        guard_kind,
        request,
    ):
        engine = create_engine(
            f"sqlite:///{tmp_path / f'{guard_kind}-tasklog.db'}",
            connect_args={"check_same_thread": False},
        )
        request.addfinalizer(engine.dispose)
        TaskLog.__table__.create(bind=engine)
        session_factory = sessionmaker(bind=engine, expire_on_commit=False)

        first_inserted = Event()
        first_commit_waiting = Event()
        allow_first_commit = Event()
        second_lock_attempted = Event()
        second_lock_acquired = Event()
        second_check_started = Event()
        counter_lock = Lock()
        session_count_lock = Lock()
        lock_acquire_count = 0
        check_count = 0
        insert_count = 0
        session_count = 0

        @contextmanager
        def session_scope():
            nonlocal session_count
            session = session_factory()
            with session_count_lock:
                session_count += 1
                current_session = session_count
            try:
                yield session
                if current_session == 1:
                    first_commit_waiting.set()
                    if not allow_first_commit.wait(timeout=5):
                        raise TimeoutError("first transaction commit was not released")
                session.commit()
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

        monkeypatch.setattr(
            TaskLogManager,
            "_get_db_session",
            staticmethod(session_scope),
        )

        original_get_guard_lock = duplicate_guard._get_duplicate_guard_lock

        def instrumented_get_guard_lock(key):
            lock = original_get_guard_lock(key)

            class ObservedLock:
                def acquire(self):
                    nonlocal lock_acquire_count
                    with counter_lock:
                        lock_acquire_count += 1
                        current_acquire = lock_acquire_count
                    if current_acquire == 2:
                        second_lock_attempted.set()
                    acquired = lock.acquire()
                    if current_acquire == 2:
                        second_lock_acquired.set()
                    return acquired

                def release(self):
                    lock.release()

            return ObservedLock()

        monkeypatch.setattr(
            duplicate_guard,
            "_get_duplicate_guard_lock",
            instrumented_get_guard_lock,
        )

        if guard_kind == "task":
            task_names = ("serialized_task", "serialized_task")
            resource_keys = ()
            check_duplicate = True
        else:
            task_names = ("resource_holder", "resource_contender")
            resource_keys = ("serialized-resource",)
            check_duplicate = False

        manager = make_manager(check_duplicate=check_duplicate)

        original_insert = TaskLogManager._insert_task_log

        def insert_and_record(repo, task_name, **kwargs):
            nonlocal insert_count
            task_log_id = original_insert(repo, task_name, **kwargs)
            with counter_lock:
                insert_count += 1
                current_insert = insert_count
            if current_insert == 1:
                first_inserted.set()
            return task_log_id

        monkeypatch.setattr(manager, "_insert_task_log", insert_and_record)

        def record_check():
            nonlocal check_count
            with counter_lock:
                check_count += 1
                current_check = check_count
            if current_check == 2:
                second_check_started.set()

        original_duplicate_check = manager._raise_if_duplicate_is_active
        original_resource_check = manager._raise_if_resource_is_active

        def record_duplicate_check(repo, task_name, *, now):
            record_check()
            return original_duplicate_check(repo, task_name, now=now)

        def record_resource_check(repo, resource_key, *, now, session):
            record_check()
            return original_resource_check(
                repo,
                resource_key,
                now=now,
                session=session,
            )

        monkeypatch.setattr(
            manager,
            "_raise_if_duplicate_is_active",
            record_duplicate_check,
        )
        monkeypatch.setattr(
            manager,
            "_raise_if_resource_is_active",
            record_resource_check,
        )

        def create_task(index):
            try:
                task_log_id = manager.create(
                    task_names[index],
                    resource_keys=resource_keys,
                )
                return "success", task_log_id
            except TaskAlreadyRunningError as exc:
                return "error", str(exc)

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(create_task, 0)
            assert first_inserted.wait(timeout=5)
            assert first_commit_waiting.wait(timeout=5)
            second = executor.submit(create_task, 1)
            try:
                assert second_lock_attempted.wait(timeout=5)
                assert second_lock_acquired.wait(timeout=0.05) is False
                assert second_check_started.wait(timeout=0.05) is False
            finally:
                allow_first_commit.set()

            first_result = first.result(timeout=5)
            second_result = second.result(timeout=5)

        assert first_result[0] == "success"
        assert second_result[0] == "error"
        assert second_check_started.is_set()
        if guard_kind == "resource":
            assert "Resource 'serialized-resource'" in second_result[1]
        with session_factory() as session:
            assert session.query(TaskLog).count() == 1


class TestTaskLogManagerUpdateSuccess:
    """Test TaskLogManager.update_success() method"""

    @pytest.mark.parametrize(
        "outcome",
        [pytest.param("success", id="success"), pytest.param("error", id="error")],
    )
    def test_update_redacts_sensitive_message_values(self, outcome):
        manager = make_manager()
        task_log_id = manager.create("test_task")
        message = "password=super-secret Authorization: Bearer secret-token"

        if outcome == "success":
            manager.update_success(task_log_id, message)
        else:
            try:
                raise ValueError("Test error message")
            except ValueError as error:
                manager.update_error(task_log_id, error, message)

        stored_message = get_latest_task_log()["message"]
        assert "super-secret" not in stored_message
        assert "secret-token" not in stored_message
        assert "password=[REDACTED]" in stored_message
        assert "Authorization: Bearer [REDACTED]" in stored_message

    def test_update_success_basic(self):
        """Update TaskLog on success"""

        manager = make_manager()

        task_log_id = manager.create("test_task")
        manager.update_success(task_log_id, "Task output message")

        log = get_latest_task_log()
        assert log["message"] == "Task output message"
        assert log["error_type"] == ""

    def test_update_success_empty_message(self):
        """Update should not update if message is empty"""

        manager = make_manager()

        task_log_id = manager.create("test_task")
        manager.update_success(task_log_id, "")

        log = get_latest_task_log()
        assert log["message"] == ""

    def test_update_success_message_logging_disabled(self):
        """Update should not update message when enable_message_logging=False"""

        # Disabled
        manager = make_manager(
            enable_message_logging=False,
            check_duplicate=False,
        )

        task_log_id = manager.create("test_task")
        manager.update_success(task_log_id, "Task output message")

        log = get_latest_task_log()
        assert log["message"] == ""

    def test_update_success_truncates_oversized_message_with_marker(self):
        """Oversized output should be capped before storage."""

        manager = make_manager(max_stored_message_chars=64)
        message = "head-" + ("x" * 100) + "-tail"

        task_log_id = manager.create("test_task")
        manager.update_success(task_log_id, message)

        stored_message = get_latest_task_log()["message"]
        assert len(stored_message) == 64
        assert MESSAGE_TRUNCATED_MARKER in stored_message
        assert stored_message.startswith("head-")
        assert stored_message.endswith("-tail")
        assert stored_message != message

    @pytest.mark.parametrize(
        "max_stored_message_chars",
        [
            pytest.param(None, id="default-setting"),
            pytest.param(object(), id="invalid-setting"),
        ],
    )
    def test_update_success_uses_default_message_cap(self, max_stored_message_chars):
        """Missing and invalid cap settings should use the default."""
        manager = (
            make_manager()
            if max_stored_message_chars is None
            else make_manager(max_stored_message_chars=max_stored_message_chars)
        )
        message = "x" * (DEFAULT_MAX_STORED_MESSAGE_CHARS + 1)

        task_log_id = manager.create("test_task")
        manager.update_success(task_log_id, message)

        stored_message = get_latest_task_log()["message"]
        assert manager.max_stored_message_chars == DEFAULT_MAX_STORED_MESSAGE_CHARS
        assert len(stored_message) == DEFAULT_MAX_STORED_MESSAGE_CHARS
        assert MESSAGE_TRUNCATED_MARKER in stored_message

    def test_update_success_persists_dict_result(self):
        """A successful mapping return value should be stored in option_json."""

        manager = make_manager(enable_message_logging=False)

        task_log_id = manager.create("test_task")
        manager.update_success(
            task_log_id,
            "",
            result={
                "processed": 2,
                "errors": 0,
                "note": "password=super-secret",
            },
        )

        log = get_latest_task_log()
        assert log["message"] == ""
        assert log["option_json"]["result"] == {
            "processed": 2,
            "errors": 0,
            "note": "password=[REDACTED]",
        }

    def test_update_success_persists_to_dict_result(self):
        """A successful object with to_dict() should be stored as a mapping."""

        class ResultSummary:
            def to_dict(self):
                return {"processed": 1, "errors": 0}

        manager = make_manager()

        task_log_id = manager.create("test_task")
        manager.update_success(task_log_id, "", result=ResultSummary())

        log = get_latest_task_log()
        assert log["option_json"]["result"] == {"processed": 1, "errors": 0}

    @pytest.mark.parametrize(
        ("result", "max_stored_message_chars"),
        [
            pytest.param(
                ["not", "a", "mapping"],
                None,
                id="non-mapping",
            ),
            pytest.param(
                {"bad": object()},
                None,
                id="not-json-serializable",
            ),
            pytest.param(
                {"payload": "head-" + ("x" * 200) + "-tail"},
                128,
                id="oversized-result",
            ),
        ],
    )
    def test_update_success_handles_structured_results(
        self,
        result,
        max_stored_message_chars,
    ):
        manager = (
            make_manager()
            if max_stored_message_chars is None
            else make_manager(max_stored_message_chars=max_stored_message_chars)
        )

        task_log_id = manager.create("test_task")
        manager.update_success(task_log_id, "", result=result)

        option_json = get_latest_task_log()["option_json"]
        if max_stored_message_chars is None:
            assert "pid_create_time" in option_json
            assert "result" not in option_json
            return

        stored_result = option_json["result"]
        stored_json = json.dumps(
            stored_result,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        assert stored_result["_truncated"] is True
        assert len(stored_json) <= 128
        assert MESSAGE_TRUNCATED_MARKER in stored_result["json"]


class TestTaskLogManagerExecutionMetadata:
    @pytest.mark.parametrize("chunked", [False, True])
    @pytest.mark.parametrize("stream_name", ["stdout", "stderr"])
    @pytest.mark.parametrize(
        ("key", "prior_assignments", "secret_key_pattern"),
        [
            (
                "session_id",
                'session_id="first" session_id="second" ',
                r"session[_-]?id",
            ),
            ("pa\u017f\u017fword", "", None),
        ],
    )
    def test_issue507_boundary_values_are_redacted_before_persistence(
        self,
        monkeypatch,
        chunked,
        stream_name,
        key,
        prior_assignments,
        secret_key_pattern,
    ):
        if secret_key_pattern is not None:
            monkeypatch.setattr(
                config.errorlog,
                "secret_key_pattern",
                secret_key_pattern,
            )

        manager = make_manager()
        sentinel = "ISSUE507_PERSISTENCE_SYNTHETIC_SECRET_SENTINEL"
        tail_chars = (
            DEFAULT_MAX_STORED_MESSAGE_CHARS - len(MESSAGE_TRUNCATED_MARKER)
        ) // 2
        construct = f'{key}="' + (" " * 9000) + sentinel + '"'
        output = (
            ("p" * 70_000)
            + prior_assignments
            + construct
            + ("s" * (tail_chars + 257 - len(construct)))
        )
        assert sentinel not in sanitize_task_message(output)

        def task_callable():
            stream = sys.stderr if stream_name == "stderr" else sys.stdout
            if chunked:
                for offset in range(0, len(output), 701):
                    stream.write(output[offset : offset + 701])
            else:
                stream.write(output)

        outcome = execute_with_task_log(
            task_name="issue507_capture_redaction_regression",
            task_callable=task_callable,
            task_log_manager=manager,
            should_track=True,
            tee=False,
        )

        assert outcome.task_log_id is not None
        stored_message = get_latest_task_log()["message"]
        assert sentinel not in stored_message

    @pytest.mark.parametrize("chunked", [False, True])
    @pytest.mark.parametrize("stream_name", ["stdout", "stderr"])
    @pytest.mark.parametrize(
        ("key", "secret_key_pattern"),
        [
            ("auth.credential", r"auth\.credential"),
            ("session/id", r"session/id"),
            ("session id", r"session id"),
        ],
    )
    def test_custom_punctuation_keys_are_redacted_before_persistence(
        self,
        monkeypatch,
        chunked,
        stream_name,
        key,
        secret_key_pattern,
    ):
        monkeypatch.setattr(
            config.errorlog,
            "secret_key_pattern",
            secret_key_pattern,
        )
        manager = make_manager()
        sentinel = "ISSUE509_PERSISTENCE_CUSTOM_KEY_SENTINEL"
        tail_chars = (
            DEFAULT_MAX_STORED_MESSAGE_CHARS - len(MESSAGE_TRUNCATED_MARKER)
        ) // 2
        construct = f'{key}="' + (" " * 9000) + sentinel + '"'
        output = (
            ("p" * 70_000)
            + "\n"
            + construct
            + ("s" * (tail_chars + 1 - len(construct)))
        )
        assert sentinel not in sanitize_task_message(output)

        def task_callable():
            stream = sys.stderr if stream_name == "stderr" else sys.stdout
            if chunked:
                for offset in range(0, len(output), 701):
                    stream.write(output[offset : offset + 701])
            else:
                stream.write(output)

        outcome = execute_with_task_log(
            task_name="custom_punctuation_key_capture_redaction_regression",
            task_callable=task_callable,
            task_log_manager=manager,
            should_track=True,
            tee=False,
        )

        assert outcome.task_log_id is not None
        stored_message = get_latest_task_log()["message"]
        assert sentinel not in stored_message

    @pytest.mark.parametrize("chunked", [False, True])
    @pytest.mark.parametrize("stream_name", ["stdout", "stderr"])
    def test_long_separator_whitespace_is_redacted_before_persistence(
        self,
        chunked,
        stream_name,
    ):
        manager = make_manager()
        sentinel = "ISSUE509_PERSISTENCE_LONG_WHITESPACE_SENTINEL"
        tail_chars = (
            DEFAULT_MAX_STORED_MESSAGE_CHARS - len(MESSAGE_TRUNCATED_MARKER)
        ) // 2
        opening = "password" + (" " * 70_000) + '="'
        construct = opening + ("x" * 9000) + " " + sentinel + ' end"'
        boundary_offset = len(opening) + 500
        output = (
            ("p" * 70_000)
            + "\n"
            + construct
            + ("s" * (tail_chars + boundary_offset - len(construct)))
        )
        assert sentinel not in sanitize_task_message(output)

        def task_callable():
            stream = sys.stderr if stream_name == "stderr" else sys.stdout
            if chunked:
                for offset in range(0, len(output), 701):
                    stream.write(output[offset : offset + 701])
            else:
                stream.write(output)

        outcome = execute_with_task_log(
            task_name="long_separator_whitespace_capture_redaction_regression",
            task_callable=task_callable,
            task_log_manager=manager,
            should_track=True,
            tee=False,
        )

        assert outcome.task_log_id is not None
        stored_message = get_latest_task_log()["message"]
        assert sentinel not in stored_message

    def test_tail_cut_inside_a_long_quoted_secret_is_redacted_before_persistence(self):
        manager = make_manager()
        sentinel = "issue505-long-quoted-secret"
        tail_chars = (
            DEFAULT_MAX_STORED_MESSAGE_CHARS - len(MESSAGE_TRUNCATED_MARKER)
        ) // 2
        prefix = "safe\n" + ("x" * (15_000 - len("safe\n")))
        padding = " ,;}]'\t" * 4_300
        output = (
            prefix
            + 'password="'
            + padding
            + r'\"'
            + sentinel
            + ("x" * (tail_chars - 9_500))
            + '"\nsafe-after-secret\n'
        )

        outcome = execute_with_task_log(
            task_name="capture_long_quoted_tail_redaction",
            task_callable=lambda: print(output, end=""),
            task_log_manager=manager,
            should_track=True,
            tee=False,
        )

        assert outcome.task_log_id is not None
        stored_message = get_latest_task_log()["message"]
        assert sentinel not in stored_message
        assert "safe-after-secret" in stored_message

    def test_tail_cut_inside_a_multiline_quoted_secret_is_redacted_before_persistence(
        self,
    ):
        manager = make_manager()
        sentinel = "issue505-multiline-tail-secret"
        tail_chars = (
            DEFAULT_MAX_STORED_MESSAGE_CHARS - len(MESSAGE_TRUNCATED_MARKER)
        ) // 2
        prefix = "safe\n" + ("x" * (15_000 - len("safe\n")))
        output = (
            prefix
            + 'password="'
            + ("a" * 5_000)
            + "\n"
            + ("b" * 21_500)
            + " "
            + ("b" * 500)
            + sentinel
            + ("z" * (tail_chars - 9_000))
            + '"'
        )

        outcome = execute_with_task_log(
            task_name="capture_multiline_quoted_tail_redaction",
            task_callable=lambda: print(output, end=""),
            task_log_manager=manager,
            should_track=True,
            tee=False,
        )

        assert outcome.task_log_id is not None
        stored_message = get_latest_task_log()["message"]
        assert sentinel not in stored_message

    def test_tail_cut_inside_a_pem_block_without_begin_marker_is_redacted_before_persistence(
        self,
    ):
        manager = make_manager()
        sentinel = "issue505-pem-tail-secret"
        tail_chars = (
            DEFAULT_MAX_STORED_MESSAGE_CHARS - len(MESSAGE_TRUNCATED_MARKER)
        ) // 2
        prefix = "safe\n" + ("x" * (15_000 - len("safe\n")))
        output = (
            prefix
            + "-----BEGIN PRIVATE KEY-----\n"
            + ("pem-data\n" * 4_000)
            + sentinel
            + ("p" * (tail_chars - 9_500))
        )

        outcome = execute_with_task_log(
            task_name="capture_pem_tail_redaction",
            task_callable=lambda: print(output, end=""),
            task_log_manager=manager,
            should_track=True,
            tee=False,
        )

        assert outcome.task_log_id is not None
        stored_message = get_latest_task_log()["message"]
        assert sentinel not in stored_message

    @pytest.mark.parametrize(
        ("opening_token", "sentinel"),
        [
            ("[SQL:", "issue505-sql-head-secret"),
            ("[parameters:", "issue505-parameters-head-secret"),
        ],
    )
    def test_incomplete_sql_and_parameters_blocks_are_redacted_at_head_cut(
        self,
        opening_token,
        sentinel,
    ):
        manager = make_manager()
        output = (
            opening_token
            + " "
            + sentinel
            + ", "
            + ("value]tail," * 12_000)
            + "]\n"
        )

        outcome = execute_with_task_log(
            task_name="capture_sql_head_cut_redaction",
            task_callable=lambda: print(output, end=""),
            task_log_manager=manager,
            should_track=True,
            tee=False,
        )

        assert outcome.task_log_id is not None
        stored_message = get_latest_task_log()["message"]
        assert sentinel not in stored_message

    @pytest.mark.parametrize(
        ("opening_token", "sentinel"),
        [
            ("[SQL:", "issue505-sql-tail-secret"),
            ("[parameters:", "issue505-parameters-tail-secret"),
        ],
    )
    def test_tail_cut_inside_sql_and_parameters_blocks_is_redacted_before_persistence(
        self,
        opening_token,
        sentinel,
    ):
        manager = make_manager()
        tail_chars = (
            DEFAULT_MAX_STORED_MESSAGE_CHARS - len(MESSAGE_TRUNCATED_MARKER)
        ) // 2
        prefix = "safe\n" * 3_000
        output = (
            prefix
            + opening_token
            + " "
            + ("x," * 15_000)
            + sentinel
            + ("y," * ((tail_chars - 9_500) // 2))
            + "]"
        )

        outcome = execute_with_task_log(
            task_name="capture_sql_tail_cut_redaction",
            task_callable=lambda: print(output, end=""),
            task_log_manager=manager,
            should_track=True,
            tee=False,
        )

        assert outcome.task_log_id is not None
        stored_message = get_latest_task_log()["message"]
        assert sentinel not in stored_message

    def test_custom_sensitive_key_split_across_writes_is_redacted_before_persistence(
        self,
        monkeypatch,
    ):
        monkeypatch.setattr(config.errorlog, "secret_key_pattern", "credential")
        manager = make_manager()
        sentinel = "issue505-custom-key-secret"
        tail_chars = (
            DEFAULT_MAX_STORED_MESSAGE_CHARS - len(MESSAGE_TRUNCATED_MARKER)
        ) // 2
        prefix = "safe\n" + ("x" * (15_000 - len("safe\n")))

        def task_callable():
            print(prefix + "creden", end="")
            print("tial=\"" + (" " * 52_000), end="")
            print(sentinel + ("x" * (tail_chars - 9_500)), end="")
            print('"', end="")

        outcome = execute_with_task_log(
            task_name="capture_custom_split_key_tail_redaction",
            task_callable=task_callable,
            task_log_manager=manager,
            should_track=True,
            tee=False,
        )

        assert outcome.task_log_id is not None
        stored_message = get_latest_task_log()["message"]
        assert sentinel not in stored_message

    def test_captured_output_is_redacted_before_tail_truncation_is_persisted(self):
        manager = make_manager()
        sentinel = "issue501-secret-sentinel"
        tail_chars = (
            DEFAULT_MAX_STORED_MESSAGE_CHARS - len(MESSAGE_TRUNCATED_MARKER)
        ) // 2
        padding = tail_chars - len(sentinel)
        output = "x" * 70000 + "password=" + sentinel + ("p" * padding)

        outcome = execute_with_task_log(
            task_name="capture_redaction_regression",
            task_callable=lambda: print(output, end=""),
            task_log_manager=manager,
            should_track=True,
            tee=False,
        )

        assert outcome.task_log_id is not None
        stored_message = get_latest_task_log()["message"]
        assert sentinel not in stored_message

    def test_truncated_multiline_unterminated_secret_is_redacted_before_persistence(self):
        manager = make_manager()
        sentinel = "issue502-multiline-secret"
        head_chars = (
            DEFAULT_MAX_STORED_MESSAGE_CHARS - len(MESSAGE_TRUNCATED_MARKER) + 1
        ) // 2
        sensitive_line = f'password="{sentinel}\n'
        prefix_chars = head_chars - len(sensitive_line)
        output = (
            "safe\n" * (prefix_chars // len("safe\n"))
            + "x" * (prefix_chars % len("safe\n"))
            + sensitive_line
            + 'second-line"\n'
            + "safe line\n" * 10_000
        )

        outcome = execute_with_task_log(
            task_name="capture_truncated_multiline_redaction_regression",
            task_callable=lambda: print(output, end=""),
            task_log_manager=manager,
            should_track=True,
            tee=False,
        )

        assert outcome.task_log_id is not None
        stored_message = get_latest_task_log()["message"]
        assert sentinel not in stored_message

    def test_captured_output_redacts_a_key_and_value_split_across_writes(self):
        manager = make_manager()
        sentinel = "issue501-split-write-secret"
        tail_chars = (
            DEFAULT_MAX_STORED_MESSAGE_CHARS - len(MESSAGE_TRUNCATED_MARKER)
        ) // 2
        padding = tail_chars - len(sentinel)

        def task_callable():
            print("prefix\n" + ("x" * 70000) + "pass", end="")
            print("word=" + sentinel + ("p" * padding), end="")

        outcome = execute_with_task_log(
            task_name="capture_split_write_redaction_regression",
            task_callable=task_callable,
            task_log_manager=manager,
            should_track=True,
            tee=False,
        )

        assert outcome.task_log_id is not None
        stored_message = get_latest_task_log()["message"]
        assert sentinel not in stored_message

    def test_combined_captured_stdout_and_stderr_are_safe_when_persisted(self):
        manager = make_manager()
        stdout_sentinel = "issue501-stdout-secret"
        stderr_sentinel = "issue501-stderr-secret"
        tail_chars = (
            DEFAULT_MAX_STORED_MESSAGE_CHARS - len(MESSAGE_TRUNCATED_MARKER)
        ) // 2
        stdout_padding = tail_chars - len(stdout_sentinel)
        stderr_padding = tail_chars - len(stderr_sentinel)

        def task_callable():
            print(
                "stdout-prefix\n"
                + ("x" * 70000)
                + "password="
                + stdout_sentinel
                + ("p" * stdout_padding),
                end="",
            )
            print(
                "stderr-prefix\n"
                + ("y" * 70000)
                + "token="
                + stderr_sentinel
                + ("q" * stderr_padding),
                file=sys.stderr,
                end="",
            )

        outcome = execute_with_task_log(
            task_name="capture_combined_redaction_regression",
            task_callable=task_callable,
            task_log_manager=manager,
            should_track=True,
            tee=False,
        )

        assert outcome.task_log_id is not None
        stored_message = get_latest_task_log()["message"]
        assert stdout_sentinel not in stored_message
        assert stderr_sentinel not in stored_message

    def test_async_cancellation_marker_survives_child_finalization(self):
        manager = make_manager()

        async def cancel_body():
            raise asyncio.CancelledError

        outcome = execute_with_task_log(
            task_name="cancelled_async_task",
            task_callable=lambda: asyncio.run(cancel_body()),
            task_log_manager=manager,
            should_track=True,
            tee=False,
        )

        assert isinstance(outcome.error, asyncio.CancelledError)
        assert outcome.task_log_id is not None
        with get_reusable_sync_transaction() as session:
            child_finalized_log = session.get(TaskLog, outcome.task_log_id)
            assert child_finalized_log.status == TaskStatus.error.value
            assert child_finalized_log.error_type == "CancelledError"
            assert "traceback" in child_finalized_log.option_json
            assert "cancellation" not in child_finalized_log.option_json

        mark_task_log_cancelled(
            outcome.task_log_id,
            asyncio.TimeoutError(),
            timeout_seconds=12.5,
        )

        with get_reusable_sync_transaction() as session:
            log = session.get(TaskLog, outcome.task_log_id)
            assert log.status == TaskStatus.error.value
            assert log.error_type == "CancelledError"
            assert log.option_json["cancellation"] == {
                "cancelled": True,
                "timed_out": True,
            }
            assert log.option_json["timeout"] == {
                "timed_out": True,
                "timeout_seconds": 12.5,
            }
            assert log.to_dict()["has_error"] is False

    def test_records_output_truncation_metadata(self):
        manager = make_manager(max_stored_message_chars=64)
        task_log_id = manager.create("test_task")

        manager.record_output_truncation(
            task_log_id,
            stdout_truncated=True,
            stderr_truncated=False,
        )

        assert get_latest_task_log()["option_json"]["output_truncation"] == {
            "max_chars_per_stream": 64,
            "stdout": True,
            "stderr": False,
        }

    def test_records_timeout_metadata(self):
        manager = make_manager()
        task_log_id = manager.create("test_task")

        manager.record_timeout(task_log_id, 12.5)

        assert get_latest_task_log()["option_json"]["timeout"] == {
            "timed_out": True,
            "timeout_seconds": 12.5,
        }

    def test_records_cancellation_metadata_without_declared_timeout(self):
        """タイムアウト未宣言のタスクでもキャンセルマーカーは書き込まれる"""
        manager = make_manager()
        task_log_id = manager.create("test_task")

        manager.record_cancellation(task_log_id, timed_out=False)

        assert get_latest_task_log()["option_json"]["cancellation"] == {
            "cancelled": True,
            "timed_out": False,
        }

    def test_records_orphaned_descendant_in_cancellation_metadata(self):
        manager = make_manager()
        task_log_id = manager.create("test_task")

        manager.record_cancellation(
            task_log_id, timed_out=True, orphaned_descendant=True
        )

        assert get_latest_task_log()["option_json"]["cancellation"] == {
            "cancelled": True,
            "timed_out": True,
            "orphaned_descendant": True,
        }

    def test_records_cancellation_metadata_alongside_timeout_metadata(self):
        """TimeoutError 経由のキャンセルは timeout ペイロードと共存する"""
        manager = make_manager()
        task_log_id = manager.create("test_task")

        manager.record_timeout(task_log_id, 12.5)
        manager.record_cancellation(task_log_id, timed_out=True)

        option_json = get_latest_task_log()["option_json"]
        assert option_json["timeout"] == {
            "timed_out": True,
            "timeout_seconds": 12.5,
        }
        assert option_json["cancellation"] == {
            "cancelled": True,
            "timed_out": True,
        }

    def test_record_cancellation_does_not_clobber_cancel_delivery_lag(self):
        """cancel_delivery_lag ペイロードを上書きせず併存させる"""
        base = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)

        with get_reusable_sync_transaction() as session:
            log = TaskLog(
                task_name="ani-video.sync-episode",
                status=TaskStatus.running.value,
                error_type="",
                message="",
                started_at=base,
            )
            session.add(log)
            session.flush()
            task_log_id = log.id

        manager = make_manager()

        manager.record_cancel_delivery_lag(
            task_log_id,
            TimeoutError(),
            300,
            observed_at=base + timedelta(seconds=343),
        )
        manager.record_cancellation(task_log_id, timed_out=False)

        option_json = get_latest_task_log()["option_json"]
        assert option_json[CANCEL_DELIVERY_LAG_OPTION_KEY]["elapsed_seconds"] == 343.0
        assert option_json["cancellation"] == {
            "cancelled": True,
            "timed_out": False,
        }

    def test_record_cancel_delivery_lag_accepts_naive_observed_at_as_utc(self):
        base = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)

        with get_reusable_sync_transaction() as session:
            log = TaskLog(
                task_name="ani-video.sync-episode",
                status=TaskStatus.running.value,
                error_type="",
                message="",
                started_at=base,
            )
            session.add(log)
            session.flush()
            task_log_id = log.id

        manager = make_manager()

        manager.record_cancel_delivery_lag(
            task_log_id,
            TimeoutError(),
            300,
            observed_at=datetime(2026, 7, 1, 9, 5, 43),
        )

        payload = get_latest_task_log()["option_json"][CANCEL_DELIVERY_LAG_OPTION_KEY]
        assert payload["elapsed_seconds"] == 343.0


class TestTaskLogManagerUpdateError:
    """Test TaskLogManager.update_error() method"""

    def test_update_error_basic(self):
        """Update TaskLog on error"""

        manager = make_manager()

        task_log_id = manager.create("test_task")

        try:
            raise ValueError("Test error message")
        except ValueError as e:
            manager.update_error(task_log_id, e, "Task output with error")

        log = get_latest_task_log()
        assert log["error_type"] == "ValueError"
        assert log["message"] == "Task output with error"
        assert log["option_json"] is not None
        assert "traceback" in log["option_json"]

    def test_update_error_message_logging_disabled(self):
        """Update should not save message when enable_message_logging=False"""

        # Disabled
        manager = make_manager(
            enable_message_logging=False,
            check_duplicate=False,
        )

        task_log_id = manager.create("test_task")

        try:
            raise ValueError("Test error message")
        except ValueError as e:
            manager.update_error(task_log_id, e, "Task output with error")

        log = get_latest_task_log()
        assert log["error_type"] == "ValueError"
        assert log["message"] == ""  # Message should be empty
        assert log["option_json"] is not None
        assert "traceback" in log["option_json"]

    def test_update_error_truncates_oversized_message_with_marker(self):
        """Error output should be capped before storage."""

        manager = make_manager(max_stored_message_chars=64)
        message = "head-" + ("x" * 100) + "-tail"
        task_log_id = manager.create("test_task")

        try:
            raise ValueError("Test error message")
        except ValueError as e:
            manager.update_error(task_log_id, e, message)

        stored_message = get_latest_task_log()["message"]
        assert len(stored_message) == 64
        assert MESSAGE_TRUNCATED_MARKER in stored_message
        assert stored_message.startswith("head-")
        assert stored_message.endswith("-tail")

    def test_update_error_preserves_existing_option_json(self):
        """Update error should preserve existing option_json"""

        manager = make_manager()

        task_log_id = manager.create("test_task", option_json={"attempt": 2})

        # Update with initial error
        try:
            raise ValueError("Test error")
        except ValueError as e:
            manager.update_error(task_log_id, e, "Output")

        # Verify traceback was saved
        log = get_latest_task_log()
        assert "traceback" in log["option_json"]
        assert log["option_json"]["attempt"] == 2
        traceback_content = log["option_json"]["traceback"]

        # Verify traceback contains the error
        assert "ValueError: Test error" in traceback_content

    def test_update_error_redacts_sensitive_traceback_values(self):

        manager = make_manager()
        task_log_id = manager.create("test_task")

        try:
            raise RuntimeError(
                "Request failed with Authorization: Bearer secret-token "
                "password=super-secret token='abc123'"
            )
        except RuntimeError as e:
            manager.update_error(task_log_id, e, "Output")

        traceback_content = get_latest_task_log()["option_json"]["traceback"]
        assert "secret-token" not in traceback_content
        assert "super-secret" not in traceback_content
        assert "abc123" not in traceback_content
        assert "[REDACTED]" in traceback_content

    def test_update_error_truncates_traceback(self, monkeypatch):

        manager = make_manager()
        task_log_id = manager.create("test_task")
        monkeypatch.setattr(
            "fast_domain.invoke.manager.traceback.format_exc",
            lambda: "x" * (MAX_STORED_TRACEBACK_CHARS + 100),
        )

        manager.update_error(task_log_id, RuntimeError("boom"), "Output")

        traceback_content = get_latest_task_log()["option_json"]["traceback"]
        assert len(traceback_content) == MAX_STORED_TRACEBACK_CHARS
        assert traceback_content.endswith("...[traceback truncated]")

    def test_record_cancel_delivery_lag_warns_for_materially_late_cancel(
        self,
        caplog,
    ):
        base = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)

        with get_reusable_sync_transaction() as session:
            log = TaskLog(
                task_name="ani-video.sync-episode",
                status=TaskStatus.running.value,
                error_type="",
                message="",
                started_at=base,
            )
            session.add(log)
            session.flush()
            task_log_id = log.id

        manager = make_manager()

        with caplog.at_level("WARNING", logger="fast_domain.invoke.manager"):
            manager.record_cancel_delivery_lag(
                task_log_id,
                TimeoutError(),
                300,
                observed_at=base + timedelta(seconds=831),
            )

        log = get_latest_task_log()
        payload = log["option_json"][CANCEL_DELIVERY_LAG_OPTION_KEY]
        assert payload == {
            "exception_type": "TimeoutError",
            "timeout_seconds": 300.0,
            "elapsed_seconds": 831.0,
            "late_seconds": 531.0,
            "threshold_seconds": 60.0,
            "warned": True,
        }
        assert "cancelled 531s late" in caplog.text
        assert "worker event loop may be starved" in caplog.text

    def test_record_cancel_delivery_lag_suppresses_ordinary_jitter(self, caplog):
        base = datetime(2026, 7, 1, 9, 0, tzinfo=timezone.utc)

        with get_reusable_sync_transaction() as session:
            log = TaskLog(
                task_name="ani-video.sync-episode",
                status=TaskStatus.running.value,
                error_type="",
                message="",
                started_at=base,
            )
            session.add(log)
            session.flush()
            task_log_id = log.id

        manager = make_manager()

        with caplog.at_level("WARNING", logger="fast_domain.invoke.manager"):
            manager.record_cancel_delivery_lag(
                task_log_id,
                TimeoutError(),
                300,
                observed_at=base + timedelta(seconds=343),
            )

        log = get_latest_task_log()
        payload = log["option_json"][CANCEL_DELIVERY_LAG_OPTION_KEY]
        assert payload["elapsed_seconds"] == 343.0
        assert payload["late_seconds"] == 43.0
        assert payload["threshold_seconds"] == 60.0
        assert payload["warned"] is False
        assert "cancelled" not in caplog.text


class TestTaskLogManagerSetArqJobId:
    def test_set_arq_job_id_updates_task_log(self):

        manager = make_manager()
        task_log_id = manager.create("test_task", status=TaskStatus.queued.value)

        manager.set_arq_job_id(task_log_id, "job-123")

        with get_reusable_sync_transaction() as session:
            log = session.query(TaskLog).filter_by(id=task_log_id).first()
            assert log.arq_job_id == "job-123"


class TestTaskLogManagerFinalize:
    """Test TaskLogManager.finalize() method"""

    def test_finalize_basic(self):
        """Finalize should set a terminal status"""

        manager = make_manager()

        task_log_id = manager.create("test_task")
        assert get_latest_task_log()["status"] == TaskStatus.running.value

        manager.finalize(task_log_id)
        assert get_latest_task_log()["status"] == TaskStatus.success.value

    def test_finalize_nonexistent_log(self):
        """Finalize should handle nonexistent log gracefully"""

        manager = make_manager()

        # Should not raise
        manager.finalize(999)
        assert get_task_logs_count() == 0

    def test_finalize_does_not_overwrite_terminal_error_with_success(self):
        """既に error 確定した TaskLog は success に戻さない"""

        manager = make_manager()

        task_log_id = manager.create("test_task")
        manager.finalize(task_log_id, status=TaskStatus.error.value)
        manager.update_success(task_log_id, "late success output")
        manager.finalize(task_log_id)

        log = get_latest_task_log()
        assert log["status"] == TaskStatus.error.value
        assert log["message"] != "late success output"

    def test_mark_running_does_not_reopen_terminal_error(self):
        """終端状態の TaskLog は running に戻さない"""

        manager = make_manager()

        task_log_id = manager.create("test_task")
        manager.finalize(task_log_id, status=TaskStatus.error.value)
        manager.mark_running(task_log_id)

        log = get_latest_task_log()
        assert log["status"] == TaskStatus.error.value


class TestTaskLogManagerGetRunningTaskNames:
    """Test TaskLogManager.get_running_task_names() method"""

    def test_get_running_task_names_returns_only_running_tasks(self):
        """Only active TaskLog rows should be returned."""

        manager = make_manager()

        running_task_id = manager.create("running_task")
        finished_task_id = manager.create("finished_task")
        manager.finalize(finished_task_id)

        running_names = TaskLogManager.get_running_task_names()

        assert "running_task" in running_names
        assert "finished_task" not in running_names

        manager.finalize(running_task_id)

    def test_get_running_task_names_returns_empty_when_all_tasks_finished(self):
        """No task names should be returned when all logs are finalized."""

        manager = make_manager()

        task_log_id = manager.create("finished_task")
        manager.finalize(task_log_id)

        running_names = TaskLogManager.get_running_task_names()

        assert running_names == set()

    @patch("fast_domain.invoke.manager.psutil")
    def test_get_running_task_names_clears_stale_records_via_psutil(self, mock_psutil):
        """Stale active records whose process is no longer alive are cleaned up."""

        manager = make_manager()

        # Create a task log but do NOT finalize it (simulates a crashed process)
        manager.create("stale_task")

        # Mock psutil: the PID no longer exists
        mock_psutil.Process.side_effect = ProcessLookupError
        mock_psutil.NoSuchProcess = ProcessLookupError

        running_names = TaskLogManager.get_running_task_names()

        # Stale task should NOT appear as running
        assert "stale_task" not in running_names

        # DB record should be moved to a terminal status
        with get_reusable_sync_transaction() as session:
            from fast_domain.invoke.models import TaskLog as TL

            log = session.query(TL).filter_by(task_name="stale_task").first()
            assert log.status == TaskStatus.error.value
            assert log.error_type == "StaleTaskProcess"
            assert "stale_task" in log.message
            assert str(log.pid) in log.message

    @patch("fast_domain.invoke.manager.psutil")
    def test_get_running_task_names_finalizes_reused_pid(self, mock_psutil):
        with get_reusable_sync_transaction() as session:
            session.add(
                TaskLog(
                    task_name="reused_pid_task",
                    status=TaskStatus.running.value,
                    error_type="",
                    message="",
                    pid=12345,
                    option_json={"pid_create_time": 100.0},
                )
            )

        process = MagicMock()
        process.create_time.return_value = 200.0
        process.is_running.return_value = True
        mock_psutil.Process.return_value = process
        mock_psutil.NoSuchProcess = ProcessLookupError

        running_names = TaskLogManager.get_running_task_names()

        assert "reused_pid_task" not in running_names
        with get_reusable_sync_transaction() as session:
            log = session.query(TaskLog).filter_by(task_name="reused_pid_task").one()
            assert log.status == TaskStatus.error.value
            assert log.error_type == "StaleTaskProcess"

    @patch("fast_domain.invoke.manager.psutil")
    def test_get_running_task_names_keeps_alive_processes(self, mock_psutil):
        """Tasks whose process is confirmed alive are returned as running."""

        manager = make_manager()

        task_log_id = manager.create("alive_task")

        # Mock psutil: process is alive
        mock_process = MagicMock()
        mock_process.is_running.return_value = True
        mock_psutil.Process.return_value = mock_process
        mock_psutil.NoSuchProcess = ProcessLookupError
        mock_process.create_time.return_value = _get_task_log_create_time(task_log_id)
        running_names = TaskLogManager.get_running_task_names()

        assert "alive_task" in running_names

    @patch("fast_domain.invoke.manager.psutil")
    def test_get_running_task_names_checks_latest_per_task_only(self, mock_psutil):
        """When a task has multiple running logs, only the latest one is checked."""

        manager = make_manager()

        # Same task name twice -> two running rows in DB
        manager.create("same_task")
        task_log_id = manager.create("same_task")

        mock_process = MagicMock()
        mock_process.is_running.return_value = True
        mock_psutil.Process.return_value = mock_process
        mock_psutil.NoSuchProcess = ProcessLookupError
        mock_process.create_time.return_value = _get_task_log_create_time(task_log_id)

        running_names = TaskLogManager.get_running_task_names()

        assert "same_task" in running_names
        assert mock_psutil.Process.call_count == 1

    def test_get_running_task_names_finalizes_stale_arq_log(self, monkeypatch):
        """Missing arq jobs should be omitted and finalized."""

        with get_reusable_sync_transaction() as session:
            session.add(
                TaskLog(
                    task_name="stale_arq_task",
                    status=TaskStatus.running.value,
                    error_type="",
                    message="",
                    pid=0,
                    arq_job_id="missing-job",
                )
            )

        monkeypatch.setattr(
            "fast_domain.invoke.manager.get_arq_job_statuses",
            lambda arq_job_ids: {arq_job_id: "not_found" for arq_job_id in arq_job_ids},
        )

        running_names = TaskLogManager.get_running_task_names()

        assert "stale_arq_task" not in running_names
        with get_reusable_sync_transaction() as session:
            log = session.query(TaskLog).filter_by(arq_job_id="missing-job").one()
            assert log.status == TaskStatus.error.value
            assert log.finished_at is not None

    def test_get_running_task_names_keeps_live_arq_log(self, monkeypatch):
        """Queued arq jobs should still be reported as running."""

        with get_reusable_sync_transaction() as session:
            session.add(
                TaskLog(
                    task_name="queued_arq_task",
                    status=TaskStatus.queued.value,
                    error_type="",
                    message="",
                    pid=0,
                    arq_job_id="queued-job",
                )
            )

        monkeypatch.setattr(
            "fast_domain.invoke.manager.get_arq_job_statuses",
            lambda arq_job_ids: {arq_job_id: "queued" for arq_job_id in arq_job_ids},
        )

        running_names = TaskLogManager.get_running_task_names()

        assert "queued_arq_task" in running_names
        with get_reusable_sync_transaction() as session:
            log = session.query(TaskLog).filter_by(arq_job_id="queued-job").one()
            assert log.status == TaskStatus.queued.value
            assert log.finished_at is None

    def test_get_running_task_names_finalizes_arq_log_past_its_timeout(self, monkeypatch):
        """ARQ logs past their path-specific timeout are finalized."""
        now = datetime.now(timezone.utc)

        with get_reusable_sync_transaction() as session:
            session.add(
                TaskLog(
                    task_name="timed_out_task",
                    status=TaskStatus.running.value,
                    error_type="",
                    message="",
                    pid=0,
                    arq_job_id="expired-job",
                    started_at=now - timedelta(seconds=121),
                )
            )

        monkeypatch.setattr(
            "fast_domain.invoke.manager.get_arq_job_statuses",
            lambda arq_job_ids: {arq_job_id: "in_progress" for arq_job_id in arq_job_ids},
        )
        running_names = TaskLogManager.get_running_task_names(
            task_timeouts={"timed_out_task": {"arq_job": 60}},
            stale_timeout_grace_seconds=60,
        )

        assert "timed_out_task" not in running_names
        with get_reusable_sync_transaction() as session:
            log = session.query(TaskLog).filter_by(task_name="timed_out_task").one()
            assert log.status == TaskStatus.error.value
            assert log.finished_at is not None
            assert log.error_type == "StaleTaskTimeout"

    @patch("fast_domain.invoke.manager.psutil")
    def test_get_running_task_names_pid_probes_live_cli_log_past_arq_timeout(
        self, mock_psutil
    ):
        now = datetime.now(timezone.utc)

        with get_reusable_sync_transaction() as session:
            session.add(
                TaskLog(
                    task_name="cli_task",
                    status=TaskStatus.running.value,
                    error_type="",
                    message="",
                    pid=12345,
                    started_at=now - timedelta(seconds=121),
                )
            )

        process = MagicMock()
        process.is_running.return_value = True
        mock_psutil.Process.return_value = process
        mock_psutil.NoSuchProcess = ProcessLookupError

        running_names = TaskLogManager.get_running_task_names(
            task_timeouts={"cli_task": {"arq_job": 60, "arq_cron": 60}},
            stale_timeout_grace_seconds=60,
        )

        assert "cli_task" in running_names
        mock_psutil.Process.assert_called_once_with(12345)
        with get_reusable_sync_transaction() as session:
            log = session.query(TaskLog).filter_by(task_name="cli_task").one()
            assert log.status == TaskStatus.running.value

    def test_get_running_task_names_uses_cron_timeout_for_cron_origin_log(
        self,
    ):
        now = datetime.now(timezone.utc)

        with get_reusable_sync_transaction() as session:
            session.add(
                TaskLog(
                    task_name="cron_task",
                    status=TaskStatus.running.value,
                    error_type="",
                    message="",
                    option_json={"execution_origin": "arq_cron"},
                    pid=0,
                    started_at=now - timedelta(seconds=121),
                )
            )

        running_names = TaskLogManager.get_running_task_names(
            task_timeouts={"cron_task": {"arq_job": 180, "arq_cron": 60}},
            stale_timeout_grace_seconds=60,
        )

        assert "cron_task" not in running_names
        with get_reusable_sync_transaction() as session:
            log = session.query(TaskLog).filter_by(task_name="cron_task").one()
            assert log.status == TaskStatus.error.value
            assert log.error_type == "StaleTaskTimeout"
