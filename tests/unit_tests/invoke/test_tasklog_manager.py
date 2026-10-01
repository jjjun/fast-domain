"""Unit tests for TaskLogManager"""

import asyncio
import json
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
from fast_domain.invoke.manager import (
    CANCEL_DELIVERY_LAG_OPTION_KEY,
    DEFAULT_MAX_STORED_MESSAGE_CHARS,
    MESSAGE_TRUNCATED_MARKER,
    TaskAlreadyRunningError,
    TaskLogManager,
)
from fast_domain.invoke.models import TaskLog, TaskStatus
from fast_domain.invoke.subprocess_runner import mark_task_log_cancelled
from fast_domain.invoke.tracking import execute_with_task_log
from fast_domain.redaction import MAX_STORED_TRACEBACK_CHARS


def _reset_task_logs_table() -> None:
    """Reset TaskLog table for testing"""
    with get_reusable_sync_transaction() as session:
        TaskLog.__table__.drop(bind=session.bind, checkfirst=True)
        TaskLog.__table__.create(bind=session.bind, checkfirst=True)


def _get_latest_task_log() -> Dict[str, object]:
    """Get the latest TaskLog as a dict"""
    with get_reusable_sync_transaction() as session:
        log = session.query(TaskLog).order_by(TaskLog.id.desc()).first()
        if log is None:
            return {}

        return {
            "task_name": log.task_name,
            "error_type": log.error_type,
            "message": log.message,
            "status": log.status,
            "pid": log.pid,
            "option_json": log.option_json,
        }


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


def _get_task_logs_count() -> int:
    """Get total count of TaskLog records"""
    with get_reusable_sync_transaction() as session:
        return session.query(TaskLog).count()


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
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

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
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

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
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")

        assert isinstance(task_log_id, int)
        assert task_log_id > 0

        log = _get_latest_task_log()
        assert log["task_name"] == "test_task"
        assert log["status"] == TaskStatus.running.value
        assert log["error_type"] == ""

    def test_create_propagates_operational_error_without_retry_or_ddl(
        self, monkeypatch
    ):
        manager = TaskLogManager({"check_duplicate": False})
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
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,  # Disabled
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        # Create first task
        manager.create("test_task")
        # Create second task with same name (should not raise)
        manager.create("test_task")

        assert _get_task_logs_count() == 2

    @patch("fast_domain.invoke.manager.psutil")
    def test_create_blocks_another_task_using_the_same_resource(self, mock_psutil):
        _reset_task_logs_table()
        mock_process = MagicMock()
        mock_process.is_running.return_value = True
        mock_psutil.Process.return_value = mock_process
        mock_psutil.NoSuchProcess = ProcessLookupError

        manager = TaskLogManager(
            {
                "enable_tracking": True,
                "enable_message_logging": True,
                "check_duplicate": False,
                "block_without_psutil": True,
            }
        )

        manager.create("login", resource_keys=("browser-profile",))

        with pytest.raises(TaskAlreadyRunningError, match="Resource 'browser-profile'"):
            manager.create("crawl", resource_keys=("browser-profile",))

    @patch("fast_domain.invoke.manager.psutil")
    def test_create_releases_stale_resource_holder(self, mock_psutil):
        _reset_task_logs_table()
        mock_psutil.Process.side_effect = ProcessLookupError
        mock_psutil.NoSuchProcess = ProcessLookupError

        manager = TaskLogManager(
            {
                "enable_tracking": True,
                "enable_message_logging": True,
                "check_duplicate": False,
                "block_without_psutil": True,
            }
        )

        old_id = manager.create("login", resource_keys=("browser-profile",))
        new_id = manager.create("crawl", resource_keys=("browser-profile",))

        with get_reusable_sync_transaction() as session:
            old_log = session.query(TaskLog).filter_by(id=old_id).one()
            new_log = session.query(TaskLog).filter_by(id=new_id).one()
            assert old_log.status == TaskStatus.error.value
            assert new_log.resource_keys == ["browser-profile"]

    def test_create_duplicate_check_enabled_same_task_completes(self):
        """Create allows same task after the previous log is finalized"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        # Create first task and finalize it
        task_log_id = manager.create("test_task")
        manager.finalize(task_log_id)

        # Create second task with same name (should work because first is finalized)
        task_log_id2 = manager.create("test_task")

        assert task_log_id != task_log_id2
        assert _get_task_logs_count() == 2

        # Verify first one is not running
        with get_reusable_sync_transaction() as session:
            log1 = session.query(TaskLog).filter_by(id=task_log_id).first()
            assert log1.status == TaskStatus.success.value

    @patch("fast_domain.invoke.manager.psutil")
    def test_create_duplicate_check_enabled_running_with_psutil(self, mock_psutil):
        """Create should raise if task is already running (with psutil)"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,
        }

        # Mock psutil to return a running process
        mock_process = MagicMock()
        mock_process.is_running.return_value = True
        mock_psutil.Process.return_value = mock_process
        mock_psutil.NoSuchProcess = ProcessLookupError

        manager = TaskLogManager(settings)

        # Create first task
        manager.create("test_task")

        # Try to create second task (should raise)
        with pytest.raises(TaskAlreadyRunningError):
            manager.create("test_task")

    @patch("fast_domain.invoke.manager.psutil", None)
    def test_create_duplicate_check_enabled_no_psutil_block_true(self):
        """Create should raise when psutil not available and block_without_psutil=True"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,  # Should block
        }
        manager = TaskLogManager(settings)

        # Create first task
        manager.create("test_task")

        # Try to create second task (should raise because psutil not available)
        with pytest.raises(TaskAlreadyRunningError):
            manager.create("test_task")

    @patch("fast_domain.invoke.manager.psutil", None)
    def test_create_duplicate_check_enabled_no_psutil_block_false(self, caplog):
        """Create should warn but succeed when psutil not available and block_without_psutil=False"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": False,  # Should not block
        }
        manager = TaskLogManager(settings)

        # Create first task
        manager.create("test_task")

        # Create second task (should warn but succeed)
        task_log_id2 = manager.create("test_task")

        assert isinstance(task_log_id2, int)
        assert _get_task_logs_count() == 2

    @patch("fast_domain.invoke.manager.psutil")
    def test_create_duplicate_check_blocks_active_log_without_pid_or_arq_job_id(
        self, mock_psutil
    ):
        """Create should block active logs whose owner cannot be verified."""
        _reset_task_logs_table()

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

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        with pytest.raises(TaskAlreadyRunningError, match="no pid or arq_job_id"):
            manager.create("orphaned_task")

        assert mock_psutil.Process.call_count == 0
        assert _get_task_logs_count() == 1

    def test_create_duplicate_check_finalizes_stale_arq_log_and_creates_new(
        self,
        monkeypatch,
    ):
        """A missing arq job should not permanently block a new enqueue."""
        _reset_task_logs_table()

        with get_reusable_sync_transaction() as session:
            session.add(
                TaskLog(
                    task_name="arq_task",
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

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        new_task_log_id = manager.create(
            "arq_task",
            status=TaskStatus.queued.value,
        )

        assert _get_task_logs_count() == 2
        with get_reusable_sync_transaction() as session:
            old_log = session.query(TaskLog).filter_by(arq_job_id="missing-job").one()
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
        _reset_task_logs_table()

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

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        new_task_log_id = manager.create("stale_process_task")

        assert _get_task_logs_count() == 2
        with get_reusable_sync_transaction() as session:
            old_log = session.query(TaskLog).filter_by(pid=12345).one()
            new_log = session.query(TaskLog).filter_by(id=new_task_log_id).one()

            assert old_log.status == TaskStatus.error.value
            assert old_log.finished_at is not None
            assert old_log.error_type == "StaleTaskProcess"
            assert "stale_process_task" in old_log.message
            assert "12345" in old_log.message
            assert new_log.status == TaskStatus.running.value

    def test_create_duplicate_check_blocks_live_arq_log(self, monkeypatch):
        """A queued arq job should still block duplicate enqueue."""
        _reset_task_logs_table()

        with get_reusable_sync_transaction() as session:
            session.add(
                TaskLog(
                    task_name="arq_task",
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

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        with pytest.raises(TaskAlreadyRunningError, match="queued-job"):
            manager.create("arq_task", status=TaskStatus.queued.value)

        assert _get_task_logs_count() == 1
        with get_reusable_sync_transaction() as session:
            log = session.query(TaskLog).filter_by(arq_job_id="queued-job").one()
            assert log.status == TaskStatus.queued.value
            assert log.finished_at is None

    @pytest.mark.parametrize("arq_status", ["queued", "in_progress", "deferred"])
    @pytest.mark.parametrize("use_resource_guard", [False, True])
    def test_create_uses_arq_status_when_pid_is_dead(
        self,
        monkeypatch,
        arq_status,
        use_resource_guard,
    ):
        """An arq job status remains authoritative when the recorded PID is dead."""
        _reset_task_logs_table()
        resource_keys = ["shared-resource"] if use_resource_guard else []

        with get_reusable_sync_transaction() as session:
            session.add(
                TaskLog(
                    task_name="arq_task",
                    status=TaskStatus.queued.value,
                    error_type="",
                    message="",
                    pid=4_000_000,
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
        manager = TaskLogManager(
            {
                "enable_tracking": True,
                "enable_message_logging": True,
                "check_duplicate": not use_resource_guard,
                "block_without_psutil": True,
            }
        )

        with pytest.raises(TaskAlreadyRunningError):
            manager.create(
                "replacement_task" if use_resource_guard else "arq_task",
                resource_keys=("shared-resource",) if use_resource_guard else (),
            )

        process.assert_not_called()
        assert _get_task_logs_count() == 1
        with get_reusable_sync_transaction() as session:
            log = session.query(TaskLog).filter_by(arq_job_id="active-job").one()
            assert log.status == TaskStatus.queued.value
            assert log.finished_at is None

    @pytest.mark.parametrize("arq_status", ["complete", "not_found"])
    def test_create_finalizes_stale_arq_log_when_pid_is_dead(
        self,
        monkeypatch,
        arq_status,
    ):
        """A finished or missing arq job is stale even when its PID is dead."""
        _reset_task_logs_table()

        with get_reusable_sync_transaction() as session:
            session.add(
                TaskLog(
                    task_name="arq_task",
                    status=TaskStatus.running.value,
                    error_type="",
                    message="",
                    pid=4_000_000,
                    arq_job_id="stale-job",
                )
            )

        monkeypatch.setattr(
            "fast_domain.invoke.manager.get_arq_job_statuses",
            lambda arq_job_ids: {arq_job_id: arq_status for arq_job_id in arq_job_ids},
        )
        process = MagicMock(side_effect=ProcessLookupError)
        monkeypatch.setattr("fast_domain.invoke.manager.psutil.Process", process)
        manager = TaskLogManager(
            {
                "enable_tracking": True,
                "enable_message_logging": True,
                "check_duplicate": True,
                "block_without_psutil": True,
            }
        )

        new_task_log_id = manager.create("arq_task", status=TaskStatus.queued.value)

        process.assert_not_called()
        assert _get_task_logs_count() == 2
        with get_reusable_sync_transaction() as session:
            old_log = session.query(TaskLog).filter_by(arq_job_id="stale-job").one()
            new_log = session.query(TaskLog).filter_by(id=new_task_log_id).one()
            assert old_log.status == TaskStatus.error.value
            assert old_log.error_type == "StaleArqJob"
            assert old_log.finished_at is not None
            assert new_log.status == TaskStatus.queued.value

    def test_create_keeps_arq_log_active_when_redis_status_is_unavailable(self, monkeypatch):
        """A failed Redis status lookup must not stale an arq TaskLog."""
        _reset_task_logs_table()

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
        manager = TaskLogManager(
            {
                "enable_tracking": True,
                "enable_message_logging": True,
                "check_duplicate": True,
                "block_without_psutil": True,
            }
        )

        with pytest.raises(TaskAlreadyRunningError, match="unavailable-job"):
            manager.create("arq_task")

        process.assert_not_called()
        assert _get_task_logs_count() == 1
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

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)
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

    @pytest.mark.parametrize("guard_kind", ["task", "resource"])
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

        manager = TaskLogManager(
            {
                "enable_tracking": True,
                "enable_message_logging": True,
                "check_duplicate": check_duplicate,
                "block_without_psutil": True,
            }
        )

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
                assert second_lock_acquired.wait(timeout=0.2) is False
                assert second_check_started.wait(timeout=0.2) is False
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

    def test_update_success_basic(self):
        """Update TaskLog on success"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")
        manager.update_success(task_log_id, "Task output message")

        log = _get_latest_task_log()
        assert log["message"] == "Task output message"
        assert log["error_type"] == ""

    def test_update_success_empty_message(self):
        """Update should not update if message is empty"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")
        manager.update_success(task_log_id, "")

        log = _get_latest_task_log()
        assert log["message"] == ""

    def test_update_success_message_logging_disabled(self):
        """Update should not update message when enable_message_logging=False"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": False,  # Disabled
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")
        manager.update_success(task_log_id, "Task output message")

        log = _get_latest_task_log()
        assert log["message"] == ""

    def test_update_success_stores_small_message_unchanged(self):
        """Small output should not be modified before storage."""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "max_stored_message_chars": 64,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")
        manager.update_success(task_log_id, "short output")

        log = _get_latest_task_log()
        assert log["message"] == "short output"

    def test_update_success_redacts_sensitive_message_values(self):
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")
        manager.update_success(
            task_log_id,
            "password=super-secret Authorization: Bearer secret-token",
        )

        stored_message = _get_latest_task_log()["message"]
        assert "super-secret" not in stored_message
        assert "secret-token" not in stored_message
        assert "password=[REDACTED]" in stored_message
        assert "Authorization: Bearer [REDACTED]" in stored_message

    def test_update_success_truncates_oversized_message_with_marker(self):
        """Oversized output should be capped before storage."""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "max_stored_message_chars": 64,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)
        message = "head-" + ("x" * 100) + "-tail"

        task_log_id = manager.create("test_task")
        manager.update_success(task_log_id, message)

        stored_message = _get_latest_task_log()["message"]
        assert len(stored_message) == 64
        assert MESSAGE_TRUNCATED_MARKER in stored_message
        assert stored_message.startswith("head-")
        assert stored_message.endswith("-tail")
        assert stored_message != message

    def test_update_success_uses_default_message_cap(self):
        """The default cap should be applied when settings omit an override."""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)
        message = "x" * (DEFAULT_MAX_STORED_MESSAGE_CHARS + 1)

        task_log_id = manager.create("test_task")
        manager.update_success(task_log_id, message)

        stored_message = _get_latest_task_log()["message"]
        assert len(stored_message) == DEFAULT_MAX_STORED_MESSAGE_CHARS
        assert MESSAGE_TRUNCATED_MARKER in stored_message

    def test_update_success_uses_default_message_cap_for_invalid_setting(self):
        """Invalid cap settings should fall back to the default."""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "max_stored_message_chars": object(),
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)
        message = "x" * (DEFAULT_MAX_STORED_MESSAGE_CHARS + 1)

        task_log_id = manager.create("test_task")
        manager.update_success(task_log_id, message)

        stored_message = _get_latest_task_log()["message"]
        assert manager.max_stored_message_chars == DEFAULT_MAX_STORED_MESSAGE_CHARS
        assert len(stored_message) == DEFAULT_MAX_STORED_MESSAGE_CHARS
        assert MESSAGE_TRUNCATED_MARKER in stored_message

    def test_update_success_persists_dict_result(self):
        """A successful mapping return value should be stored in option_json."""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": False,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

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

        log = _get_latest_task_log()
        assert log["message"] == ""
        assert log["option_json"]["result"] == {
            "processed": 2,
            "errors": 0,
            "note": "password=[REDACTED]",
        }

    def test_update_success_persists_to_dict_result(self):
        """A successful object with to_dict() should be stored as a mapping."""
        _reset_task_logs_table()

        class ResultSummary:
            def to_dict(self):
                return {"processed": 1, "errors": 0}

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")
        manager.update_success(task_log_id, "", result=ResultSummary())

        log = _get_latest_task_log()
        assert log["option_json"]["result"] == {"processed": 1, "errors": 0}

    def test_update_success_ignores_non_mapping_result(self):
        """Non-mapping return values should not populate option_json."""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")
        manager.update_success(task_log_id, "", result=["not", "a", "mapping"])

        log = _get_latest_task_log()
        assert log["option_json"] is None

    def test_update_success_ignores_non_json_serializable_result(self):
        """Mappings that cannot be serialized as JSON should be ignored."""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")
        manager.update_success(task_log_id, "", result={"bad": object()})

        log = _get_latest_task_log()
        assert log["option_json"] is None

    def test_update_success_truncates_oversized_result(self):
        """Oversized structured results should be capped before storage."""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "max_stored_message_chars": 128,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)
        result = {"payload": "head-" + ("x" * 200) + "-tail"}

        task_log_id = manager.create("test_task")
        manager.update_success(task_log_id, "", result=result)

        stored_result = _get_latest_task_log()["option_json"]["result"]
        stored_json = json.dumps(
            stored_result,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        assert stored_result["_truncated"] is True
        assert len(stored_json) <= 128
        assert MESSAGE_TRUNCATED_MARKER in stored_result["json"]


class TestTaskLogManagerExecutionMetadata:
    def test_async_cancellation_marker_survives_child_finalization(self):
        _reset_task_logs_table()
        manager = TaskLogManager(
            {
                "enable_tracking": True,
                "check_duplicate": False,
            }
        )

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
        _reset_task_logs_table()
        manager = TaskLogManager(
            {
                "enable_tracking": True,
                "max_stored_message_chars": 64,
                "check_duplicate": False,
            }
        )
        task_log_id = manager.create("test_task")

        manager.record_output_truncation(
            task_log_id,
            stdout_truncated=True,
            stderr_truncated=False,
        )

        assert _get_latest_task_log()["option_json"]["output_truncation"] == {
            "max_chars_per_stream": 64,
            "stdout": True,
            "stderr": False,
        }

    def test_records_timeout_metadata(self):
        _reset_task_logs_table()
        manager = TaskLogManager(
            {
                "enable_tracking": True,
                "check_duplicate": False,
            }
        )
        task_log_id = manager.create("test_task")

        manager.record_timeout(task_log_id, 12.5)

        assert _get_latest_task_log()["option_json"]["timeout"] == {
            "timed_out": True,
            "timeout_seconds": 12.5,
        }

    def test_records_cancellation_metadata_without_declared_timeout(self):
        """タイムアウト未宣言のタスクでもキャンセルマーカーは書き込まれる"""
        _reset_task_logs_table()
        manager = TaskLogManager(
            {
                "enable_tracking": True,
                "check_duplicate": False,
            }
        )
        task_log_id = manager.create("test_task")

        manager.record_cancellation(task_log_id, timed_out=False)

        assert _get_latest_task_log()["option_json"]["cancellation"] == {
            "cancelled": True,
            "timed_out": False,
        }

    def test_records_cancellation_metadata_alongside_timeout_metadata(self):
        """TimeoutError 経由のキャンセルは timeout ペイロードと共存する"""
        _reset_task_logs_table()
        manager = TaskLogManager(
            {
                "enable_tracking": True,
                "check_duplicate": False,
            }
        )
        task_log_id = manager.create("test_task")

        manager.record_timeout(task_log_id, 12.5)
        manager.record_cancellation(task_log_id, timed_out=True)

        option_json = _get_latest_task_log()["option_json"]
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
        _reset_task_logs_table()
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

        manager = TaskLogManager(
            {
                "enable_tracking": True,
                "check_duplicate": False,
            }
        )

        manager.record_cancel_delivery_lag(
            task_log_id,
            TimeoutError(),
            300,
            observed_at=base + timedelta(seconds=343),
        )
        manager.record_cancellation(task_log_id, timed_out=False)

        option_json = _get_latest_task_log()["option_json"]
        assert option_json[CANCEL_DELIVERY_LAG_OPTION_KEY]["elapsed_seconds"] == 343.0
        assert option_json["cancellation"] == {
            "cancelled": True,
            "timed_out": False,
        }

    def test_record_cancel_delivery_lag_accepts_naive_observed_at_as_utc(self):
        _reset_task_logs_table()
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

        manager = TaskLogManager(
            {
                "enable_tracking": True,
                "check_duplicate": False,
            }
        )

        manager.record_cancel_delivery_lag(
            task_log_id,
            TimeoutError(),
            300,
            observed_at=datetime(2026, 7, 1, 9, 5, 43),
        )

        payload = _get_latest_task_log()["option_json"][CANCEL_DELIVERY_LAG_OPTION_KEY]
        assert payload["elapsed_seconds"] == 343.0


class TestTaskLogManagerUpdateError:
    """Test TaskLogManager.update_error() method"""

    def test_update_error_basic(self):
        """Update TaskLog on error"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")

        try:
            raise ValueError("Test error message")
        except ValueError as e:
            manager.update_error(task_log_id, e, "Task output with error")

        log = _get_latest_task_log()
        assert log["error_type"] == "ValueError"
        assert log["message"] == "Task output with error"
        assert log["option_json"] is not None
        assert "traceback" in log["option_json"]

    def test_update_error_message_logging_disabled(self):
        """Update should not save message when enable_message_logging=False"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": False,  # Disabled
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")

        try:
            raise ValueError("Test error message")
        except ValueError as e:
            manager.update_error(task_log_id, e, "Task output with error")

        log = _get_latest_task_log()
        assert log["error_type"] == "ValueError"
        assert log["message"] == ""  # Message should be empty
        assert log["option_json"] is not None
        assert "traceback" in log["option_json"]

    def test_update_error_truncates_oversized_message_with_marker(self):
        """Error output should be capped before storage."""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "max_stored_message_chars": 64,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)
        message = "head-" + ("x" * 100) + "-tail"
        task_log_id = manager.create("test_task")

        try:
            raise ValueError("Test error message")
        except ValueError as e:
            manager.update_error(task_log_id, e, message)

        stored_message = _get_latest_task_log()["message"]
        assert len(stored_message) == 64
        assert MESSAGE_TRUNCATED_MARKER in stored_message
        assert stored_message.startswith("head-")
        assert stored_message.endswith("-tail")

    def test_update_error_redacts_sensitive_message_values(self):
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)
        task_log_id = manager.create("test_task")

        try:
            raise ValueError("Test error message")
        except ValueError as e:
            manager.update_error(
                task_log_id,
                e,
                "password=super-secret Authorization: Bearer secret-token",
            )

        stored_message = _get_latest_task_log()["message"]
        assert "super-secret" not in stored_message
        assert "secret-token" not in stored_message
        assert "password=[REDACTED]" in stored_message
        assert "Authorization: Bearer [REDACTED]" in stored_message

    def test_update_error_preserves_existing_option_json(self):
        """Update error should preserve existing option_json"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")

        # Update with initial error
        try:
            raise ValueError("Test error")
        except ValueError as e:
            manager.update_error(task_log_id, e, "Output")

        # Verify traceback was saved
        log = _get_latest_task_log()
        assert "traceback" in log["option_json"]
        traceback_content = log["option_json"]["traceback"]

        # Verify traceback contains the error
        assert "ValueError: Test error" in traceback_content

    def test_update_error_redacts_sensitive_traceback_values(self):
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)
        task_log_id = manager.create("test_task")

        try:
            raise RuntimeError(
                "Request failed with Authorization: Bearer secret-token "
                "password=super-secret token='abc123'"
            )
        except RuntimeError as e:
            manager.update_error(task_log_id, e, "Output")

        traceback_content = _get_latest_task_log()["option_json"]["traceback"]
        assert "secret-token" not in traceback_content
        assert "super-secret" not in traceback_content
        assert "abc123" not in traceback_content
        assert "[REDACTED]" in traceback_content

    def test_update_error_truncates_traceback(self, monkeypatch):
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)
        task_log_id = manager.create("test_task")
        monkeypatch.setattr(
            "fast_domain.invoke.manager.traceback.format_exc",
            lambda: "x" * (MAX_STORED_TRACEBACK_CHARS + 100),
        )

        manager.update_error(task_log_id, RuntimeError("boom"), "Output")

        traceback_content = _get_latest_task_log()["option_json"]["traceback"]
        assert len(traceback_content) == MAX_STORED_TRACEBACK_CHARS
        assert traceback_content.endswith("...[traceback truncated]")

    def test_record_cancel_delivery_lag_warns_for_materially_late_cancel(
        self,
        caplog,
    ):
        _reset_task_logs_table()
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

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        with caplog.at_level("WARNING", logger="fast_domain.invoke.manager"):
            manager.record_cancel_delivery_lag(
                task_log_id,
                TimeoutError(),
                300,
                observed_at=base + timedelta(seconds=831),
            )

        log = _get_latest_task_log()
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
        _reset_task_logs_table()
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

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        with caplog.at_level("WARNING", logger="fast_domain.invoke.manager"):
            manager.record_cancel_delivery_lag(
                task_log_id,
                TimeoutError(),
                300,
                observed_at=base + timedelta(seconds=343),
            )

        log = _get_latest_task_log()
        payload = log["option_json"][CANCEL_DELIVERY_LAG_OPTION_KEY]
        assert payload["elapsed_seconds"] == 343.0
        assert payload["late_seconds"] == 43.0
        assert payload["threshold_seconds"] == 60.0
        assert payload["warned"] is False
        assert "cancelled" not in caplog.text


class TestTaskLogManagerSetArqJobId:
    def test_set_arq_job_id_updates_task_log(self):
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)
        task_log_id = manager.create("test_task", status=TaskStatus.queued.value)

        manager.set_arq_job_id(task_log_id, "job-123")

        with get_reusable_sync_transaction() as session:
            log = session.query(TaskLog).filter_by(id=task_log_id).first()
            assert log.arq_job_id == "job-123"


class TestTaskLogManagerFinalize:
    """Test TaskLogManager.finalize() method"""

    def test_finalize_basic(self):
        """Finalize should set a terminal status"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")
        assert _get_latest_task_log()["status"] == TaskStatus.running.value

        manager.finalize(task_log_id)
        assert _get_latest_task_log()["status"] not in {
            TaskStatus.queued.value,
            TaskStatus.running.value,
        }

    def test_finalize_nonexistent_log(self):
        """Finalize should handle nonexistent log gracefully"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        # Should not raise
        manager.finalize(999)

    def test_finalize_does_not_overwrite_terminal_error_with_success(self):
        """既に error 確定した TaskLog は success に戻さない"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")
        manager.finalize(task_log_id, status=TaskStatus.error.value)
        manager.update_success(task_log_id, "late success output")
        manager.finalize(task_log_id)

        log = _get_latest_task_log()
        assert log["status"] == TaskStatus.error.value
        assert log["message"] != "late success output"

    def test_mark_running_does_not_reopen_terminal_error(self):
        """終端状態の TaskLog は running に戻さない"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("test_task")
        manager.finalize(task_log_id, status=TaskStatus.error.value)
        manager.mark_running(task_log_id)

        log = _get_latest_task_log()
        assert log["status"] == TaskStatus.error.value


class TestTaskLogManagerGetRunningTaskNames:
    """Test TaskLogManager.get_running_task_names() method"""

    def test_get_running_task_names_returns_only_running_tasks(self):
        """Only active TaskLog rows should be returned."""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        running_task_id = manager.create("running_task")
        finished_task_id = manager.create("finished_task")
        manager.finalize(finished_task_id)

        running_names = TaskLogManager.get_running_task_names()

        assert "running_task" in running_names
        assert "finished_task" not in running_names

        manager.finalize(running_task_id)

    def test_get_running_task_names_returns_empty_when_all_tasks_finished(self):
        """No task names should be returned when all logs are finalized."""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        task_log_id = manager.create("finished_task")
        manager.finalize(task_log_id)

        running_names = TaskLogManager.get_running_task_names()

        assert running_names == set()

    @patch("fast_domain.invoke.manager.psutil")
    def test_get_running_task_names_clears_stale_records_via_psutil(self, mock_psutil):
        """Stale active records whose process is no longer alive are cleaned up."""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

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
            assert log.status not in {TaskStatus.queued.value, TaskStatus.running.value}
            assert log.error_type == "StaleTaskProcess"
            assert "stale_task" in log.message
            assert str(log.pid) in log.message

    @patch("fast_domain.invoke.manager.psutil")
    def test_get_running_task_names_keeps_alive_processes(self, mock_psutil):
        """Tasks whose process is confirmed alive are returned as running."""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        manager.create("alive_task")

        # Mock psutil: process is alive
        mock_process = MagicMock()
        mock_process.is_running.return_value = True
        mock_psutil.Process.return_value = mock_process
        mock_psutil.NoSuchProcess = ProcessLookupError

        running_names = TaskLogManager.get_running_task_names()

        assert "alive_task" in running_names

    @patch("fast_domain.invoke.manager.psutil")
    def test_get_running_task_names_checks_latest_per_task_only(self, mock_psutil):
        """When a task has multiple running logs, only the latest one is checked."""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        # Same task name twice -> two running rows in DB
        manager.create("same_task")
        manager.create("same_task")

        mock_process = MagicMock()
        mock_process.is_running.return_value = True
        mock_psutil.Process.return_value = mock_process
        mock_psutil.NoSuchProcess = ProcessLookupError

        running_names = TaskLogManager.get_running_task_names()

        assert "same_task" in running_names
        assert mock_psutil.Process.call_count == 1

    def test_get_running_task_names_finalizes_stale_arq_log(self, monkeypatch):
        """Missing arq jobs should be omitted and finalized."""
        _reset_task_logs_table()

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
        _reset_task_logs_table()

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
        _reset_task_logs_table()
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
        _reset_task_logs_table()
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
        _reset_task_logs_table()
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


class TestTaskLogManagerIntegration:
    """Integration tests for TaskLogManager"""

    def test_complete_workflow_success(self):
        """Complete workflow: create -> update_success -> finalize"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        # Create
        task_log_id = manager.create("test_task")
        assert isinstance(task_log_id, int)

        # Update success
        manager.update_success(task_log_id, "Output from task")
        log = _get_latest_task_log()
        assert log["message"] == "Output from task"
        assert log["error_type"] == ""

        # Finalize
        manager.finalize(task_log_id)
        log = _get_latest_task_log()
        assert log["status"] not in {TaskStatus.queued.value, TaskStatus.running.value}

    def test_complete_workflow_error(self):
        """Complete workflow: create -> update_error -> finalize"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": True,
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        # Create
        task_log_id = manager.create("error_task")

        # Update error
        try:
            raise RuntimeError("Task failed!")
        except RuntimeError as e:
            manager.update_error(task_log_id, e, "Task output with error")

        log = _get_latest_task_log()
        assert log["error_type"] == "RuntimeError"
        assert "Task output with error" in log["message"]

        # Finalize
        manager.finalize(task_log_id)
        log = _get_latest_task_log()
        assert log["status"] not in {TaskStatus.queued.value, TaskStatus.running.value}

    def test_multiple_tasks_concurrent(self):
        """Test multiple tasks can be tracked concurrently"""
        _reset_task_logs_table()

        settings = {
            "enable_tracking": True,
            "enable_message_logging": True,
            "check_duplicate": False,  # Allow duplicates
            "block_without_psutil": True,
        }
        manager = TaskLogManager(settings)

        # Create multiple tasks
        task_log_id1 = manager.create("task1")
        task_log_id2 = manager.create("task2")
        task_log_id3 = manager.create("task1")  # Another task1

        assert task_log_id1 != task_log_id2
        assert task_log_id2 != task_log_id3

        # Update them independently
        manager.update_success(task_log_id1, "Output 1")
        manager.update_success(task_log_id2, "Output 2")

        try:
            raise ValueError("Error in task 3")
        except ValueError as e:
            manager.update_error(task_log_id3, e, "Output 3 with error")

        # Finalize all
        manager.finalize(task_log_id1)
        manager.finalize(task_log_id2)
        manager.finalize(task_log_id3)

        # Verify all are finalized
        assert _get_task_logs_count() == 3
        with get_reusable_sync_transaction() as session:
            all_logs = session.query(TaskLog).all()
            for log in all_logs:
                assert log.status not in {
                    TaskStatus.queued.value,
                    TaskStatus.running.value,
                }
