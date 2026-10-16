"""PostgreSQL integration coverage for fail-closed resource ownership."""

import os
import uuid
from contextlib import contextmanager
from multiprocessing import get_context

import pytest
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.orm import sessionmaker

from fast_domain.invoke.manager import TaskLogManager
from fast_domain.invoke.models import (
    RemoteResourceOwnership,
    RemoteResourceRecoveryAudit,
    TaskLog,
)
from fast_domain.invoke.remote_resources import (
    RemoteResourceBusyError,
    RemoteResourceOwnershipService,
)

POSTGRES_URL = os.getenv("FAST_DOMAIN_TEST_POSTGRES_URL")
pytestmark = [
    pytest.mark.allow_network,
    pytest.mark.skipif(
        not POSTGRES_URL,
        reason="FAST_DOMAIN_TEST_POSTGRES_URL is required for PostgreSQL integration coverage",
    ),
]


def _acquire_in_process(url, schema, ready, start, result):
    engine = create_engine(
        url, connect_args={"connect_timeout": 5, "options": f"-csearch_path={schema}"}
    )
    session = sessionmaker(bind=engine)()
    ready.set()
    start.wait(10)
    try:
        RemoteResourceOwnershipService(session).acquire(["process-race"])
        session.commit()
        result.put("acquired")
    except RemoteResourceBusyError:
        session.rollback()
        result.put("busy")
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def postgres_schema():
    schema = "issue398_" + uuid.uuid4().hex
    admin = create_engine(POSTGRES_URL, connect_args={"connect_timeout": 5})
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(
        POSTGRES_URL,
        connect_args={
            "connect_timeout": 5,
            "options": f"-csearch_path={schema} -clock_timeout=5000 -cstatement_timeout=10000",
        },
    )
    engine.test_schema = schema
    for model in (TaskLog, RemoteResourceOwnership, RemoteResourceRecoveryAudit):
        model.__table__.create(engine)
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


@pytest.fixture
def manager(monkeypatch, postgres_schema):
    factory = sessionmaker(bind=postgres_schema)

    @contextmanager
    def transaction():
        with factory.begin() as session:
            yield session

    monkeypatch.setattr(TaskLogManager, "_get_db_session", staticmethod(transaction))
    return TaskLogManager({"check_duplicate": False})


@pytest.fixture
def manager_no_autoflush(monkeypatch, postgres_schema):
    """TaskLogManager on autoflush=False sessions, as repom configures them."""
    factory = sessionmaker(bind=postgres_schema, autoflush=False)

    @contextmanager
    def transaction():
        with factory.begin() as session:
            yield session

    monkeypatch.setattr(TaskLogManager, "_get_db_session", staticmethod(transaction))
    return TaskLogManager({"check_duplicate": False})


def recover(service, claim):
    return service.recover(
        resource_key=claim.resource_key,
        expected_token=claim.token,
        confirmed_stopped=True,
        actor="operator",
        reason="stopped",
        evidence="verified",
    )


def test_manager_create_remote_policy_does_not_reenter_duplicate_guard(
    monkeypatch, postgres_schema
):
    session_factory = sessionmaker(bind=postgres_schema)

    @contextmanager
    def transaction():
        session = session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    monkeypatch.setattr(TaskLogManager, "_get_db_session", staticmethod(transaction))
    manager = TaskLogManager({"check_duplicate": False})

    task_log_id = manager.create(
        "remote",
        resource_keys=("manager-boundary",),
        resource_policy="remote_fail_closed",
    )

    with session_factory() as session:
        ownership = session.query(RemoteResourceOwnership).one()
        assert ownership.task_log_id == task_log_id
        assert ownership.status == "held"


@pytest.mark.parametrize(
    ("status", "resource_keys", "is_busy"),
    [
        ("queued", ["other"], False),
        ("running", ["a"], True),
        ("queued", ["other", "a"], True),
        ("running", ["ab"], False),
    ],
)
def test_legacy_resource_filter_matches_exact_json_array_members(
    postgres_schema, status, resource_keys, is_busy
):
    with sessionmaker(bind=postgres_schema).begin() as session:
        session.add(
            TaskLog(
                task_name="legacy",
                status=status,
                resource_keys=resource_keys,
            )
        )
        session.flush()

        service = RemoteResourceOwnershipService(session)
        if is_busy:
            with pytest.raises(RemoteResourceBusyError):
                service.acquire(["a"])
        else:
            assert [claim.resource_key for claim in service.acquire(["a"])] == ["a"]


def test_separate_process_claims_are_mutually_exclusive(postgres_schema):
    context = get_context("spawn")
    ready_one = context.Event()
    ready_two = context.Event()
    start = context.Event()
    result = context.Queue()
    processes = [
        context.Process(
            target=_acquire_in_process,
            args=(POSTGRES_URL, postgres_schema.test_schema, ready, start, result),
        )
        for ready in (ready_one, ready_two)
    ]
    for process in processes:
        process.start()
    assert ready_one.wait(10)
    assert ready_two.wait(10)
    start.set()
    for process in processes:
        process.join(15)
        assert process.exitcode == 0

    outcomes = sorted(result.get(timeout=2) for _ in processes)
    assert outcomes == ["acquired", "busy"]


def test_atomic_multikey_and_mutual_legacy_exclusion(manager, postgres_schema):
    factory = sessionmaker(bind=postgres_schema)
    manager.create("legacy", resource_keys=("busy",))
    with factory.begin() as session:
        service = RemoteResourceOwnershipService(session)
        with pytest.raises(RemoteResourceBusyError):
            service.acquire(["free", "busy"])
        assert session.scalars(select(RemoteResourceOwnership)).all() == []
        service.acquire(["protected"])
    from fast_domain.invoke.manager import TaskAlreadyRunningError

    with pytest.raises(TaskAlreadyRunningError):
        manager.create("legacy-two", resource_keys=("protected",))


def test_partial_recovery_invalidates_old_queued_multikey_job(manager, postgres_schema):
    from fast_domain.invoke.remote_resources import RemoteResourceClaim
    from fast_domain.invoke.tracking import execute_with_task_log

    factory = sessionmaker(bind=postgres_schema)
    log_id = manager.create(
        "old",
        status="queued",
        resource_keys=("a", "b"),
        resource_policy="remote_fail_closed",
    )
    with factory.begin() as session:
        service = RemoteResourceOwnershipService(session)
        claims = {
            claim.resource_key: claim.token
            for claim in service.get_claims_for_task_log(log_id)
        }
        assert recover(service, RemoteResourceClaim("a", claims["a"]))
    with factory.begin() as session:
        replacement = RemoteResourceOwnershipService(session).acquire(["a"])[0]
    called = []
    with pytest.raises(RuntimeError, match="no longer eligible"):
        execute_with_task_log(
            task_name="old",
            task_callable=lambda: called.append(True),
            task_log_manager=manager,
            should_track=False,
            tee=False,
            task_log_id=log_id,
        )
    assert not called
    manager.finalize(log_id, remote_acknowledged_completion=True)
    with factory() as session:
        row = session.scalar(
            select(RemoteResourceOwnership).where(
                RemoteResourceOwnership.resource_key == "a"
            )
        )
        assert (row.token, row.status) == (replacement.token, "held")


def test_one_time_delivery_and_fresh_running_claim(manager, postgres_schema):
    queued = manager.create(
        "queued",
        status="queued",
        resource_keys=("queued",),
        resource_policy="remote_fail_closed",
    )
    assert manager.mark_running(queued) is True
    assert manager.mark_running(queued) is False
    running = manager.create(
        "running", resource_keys=("running",), resource_policy="remote_fail_closed"
    )
    assert manager.mark_running(running) is False


@pytest.mark.parametrize(
    "acknowledged,status,expected",
    [
        (True, "success", "released"),
        (False, "success", "quarantined"),
        (True, "error", "quarantined"),
        (True, "cancelled", "quarantined"),
    ],
)
def test_terminal_and_purge_preserve_ownership(
    manager, postgres_schema, acknowledged, status, expected
):
    factory = sessionmaker(bind=postgres_schema)
    log_id = manager.create(
        "terminal", resource_keys=("terminal",), resource_policy="remote_fail_closed"
    )
    manager.finalize(log_id, status=status, remote_acknowledged_completion=acknowledged)
    with factory.begin() as session:
        row = session.scalar(select(RemoteResourceOwnership))
        assert row.status == expected
        session.delete(session.get(TaskLog, log_id))
    with factory() as session:
        assert session.scalar(select(RemoteResourceOwnership)).status == expected


@pytest.mark.parametrize(
    "create_status,acknowledged,final_status,expected",
    [
        ("running", True, None, "released"),
        ("queued", False, None, "released"),
        ("running", False, None, "quarantined"),
        ("running", True, "error", "quarantined"),
    ],
)
def test_finalize_ownership_without_autoflush(
    manager_no_autoflush,
    postgres_schema,
    create_status,
    acknowledged,
    final_status,
    expected,
):
    log_id = manager_no_autoflush.create(
        "no-autoflush",
        status=create_status,
        resource_keys=("no-autoflush",),
        resource_policy="remote_fail_closed",
    )
    manager_no_autoflush.finalize(
        log_id, status=final_status, remote_acknowledged_completion=acknowledged
    )
    with sessionmaker(bind=postgres_schema)() as session:
        row = session.scalar(select(RemoteResourceOwnership))
        assert row.status == expected
        if expected == "released":
            assert row.quarantine_reason == ""


def test_recovery_snapshot_and_stale_identity_cache(postgres_schema):
    factory = sessionmaker(bind=postgres_schema, expire_on_commit=False)
    with factory() as old:
        service = RemoteResourceOwnershipService(old)
        claim = service.acquire(["key"])[0]
        cached = old.scalar(select(RemoteResourceOwnership))
        old.commit()
        with factory.begin() as other:
            other_service = RemoteResourceOwnershipService(other)
            assert recover(other_service, claim)
            replacement = other_service.acquire(["key"])[0]
        assert cached.token == claim.token  # identity map is deliberately stale
        assert service.release(claim) is False
        assert recover(service, claim) is False
        old.commit()
        with factory() as session:
            row = session.scalar(select(RemoteResourceOwnership))
            audit = session.scalar(select(RemoteResourceRecoveryAudit))
            assert row.token == replacement.token and row.status == "held"
            assert audit.token == claim.token
            assert audit.previous_host_id
            assert audit.previous_pid
            assert audit.previous_status == "held"
            assert audit.previous_policy == "remote_fail_closed"
            assert audit.previous_acquired_at


def test_audit_failure_rolls_back_recovery(postgres_schema):
    factory = sessionmaker(bind=postgres_schema)
    with factory.begin() as session:
        claim = RemoteResourceOwnershipService(session).acquire(["audit"])[0]

    def fail_audit(mapper, connection, target):
        raise RuntimeError("audit unavailable")

    event.listen(RemoteResourceRecoveryAudit, "before_insert", fail_audit)
    try:
        with pytest.raises(RuntimeError, match="audit unavailable"):
            with factory.begin() as session:
                recover(RemoteResourceOwnershipService(session), claim)
    finally:
        event.remove(RemoteResourceRecoveryAudit, "before_insert", fail_audit)
    with factory() as session:
        assert session.scalar(select(RemoteResourceOwnership)).status == "held"
        assert session.scalars(select(RemoteResourceRecoveryAudit)).all() == []


@pytest.mark.parametrize("confirmation", [False, "true", 1, None])
def test_recovery_requires_real_boolean(postgres_schema, confirmation):
    with sessionmaker(bind=postgres_schema).begin() as session:
        service = RemoteResourceOwnershipService(session)
        claim = service.acquire(["confirm"])[0]
        with pytest.raises(ValueError):
            service.recover(
                resource_key="confirm",
                expected_token=claim.token,
                confirmed_stopped=confirmation,
                actor="a",
                reason="r",
                evidence="e",
            )
        assert session.scalar(select(RemoteResourceOwnership)).status == "held"


def test_background_work_survives_cancellation_but_resource_stays_blocked(
    manager, postgres_schema
):
    import asyncio
    import threading

    from fast_domain.invoke.manager import TaskAlreadyRunningError
    from fast_domain.invoke.tracking import execute_with_task_log

    started, stop = threading.Event(), threading.Event()
    thread = threading.Thread(
        target=lambda: (started.set(), stop.wait(10)), daemon=True
    )

    def body():
        thread.start()
        assert started.wait(2)
        raise asyncio.CancelledError()

    try:
        outcome = execute_with_task_log(
            task_name="background",
            task_callable=body,
            task_log_manager=manager,
            should_track=True,
            tee=False,
            resource_keys=("background",),
            resource_policy="remote_fail_closed",
            remote_acknowledged_completion=True,
        )
        assert isinstance(outcome.error, asyncio.CancelledError)
        assert thread.is_alive()
        with pytest.raises(TaskAlreadyRunningError):
            manager.create("replacement", resource_keys=("background",))
        with sessionmaker(bind=postgres_schema)() as session:
            assert (
                session.scalar(select(RemoteResourceOwnership)).status == "quarantined"
            )
    finally:
        stop.set()
        thread.join(2)


def test_recovered_running_task_allows_same_name_replacement(manager, postgres_schema):
    from fast_domain.invoke.remote_resources import RemoteResourceClaim

    manager.check_duplicate = True
    old_id = manager.create(
        "same",
        status="queued",
        resource_keys=("same",),
        resource_policy="remote_fail_closed",
    )
    with sessionmaker(bind=postgres_schema).begin() as session:
        (claim,) = RemoteResourceOwnershipService(session).get_claims_for_task_log(
            old_id
        )
        assert recover(
            RemoteResourceOwnershipService(session),
            RemoteResourceClaim("same", claim.token),
        )
    replacement = manager.create(
        "same",
        status="queued",
        resource_keys=("same",),
        resource_policy="remote_fail_closed",
    )
    assert replacement != old_id
    assert manager.mark_running(old_id) is False
    assert manager.mark_running(replacement) is True


@pytest.mark.parametrize(
    ("probe", "expected_ownership_status"),
    [
        ("missing_pid", "quarantined"),
        ("missing_psutil", "held"),
        ("arq_not_found", "quarantined"),
        ("arq_unknown", "held"),
        ("timeout_arq_job", "quarantined"),
        ("timeout_arq_cron", "quarantined"),
        ("timeout_cli_run", "held"),
    ],
)
def test_reconciliation_does_not_free_remote_ownership(
    manager, postgres_schema, monkeypatch, probe, expected_ownership_status
):
    from datetime import datetime, timedelta, timezone

    import fast_domain.invoke.manager as manager_module
    from fast_domain.invoke.manager import TaskResourceBusyError

    factory = sessionmaker(bind=postgres_schema)
    log_id = manager.create(
        "reconcile", resource_keys=("reconcile",), resource_policy="remote_fail_closed"
    )
    with factory.begin() as session:
        row = session.get(TaskLog, log_id)
        row.started_at = datetime.now(timezone.utc) - timedelta(hours=2)
        row.pid = 0
        if probe in {"arq_not_found", "arq_unknown"}:
            row.arq_job_id = "gone"
        elif probe == "timeout_arq_job":
            row.arq_job_id = "live"
        elif probe == "timeout_arq_cron":
            row.option_json = {**row.option_json, "execution_origin": "arq_cron"}
        elif probe == "missing_pid":
            row.pid = 2147483647
        ownership = session.scalar(select(RemoteResourceOwnership))
        ownership.host_id = "different-host"
        ownership.pid = 2147483647
    if probe == "missing_psutil":
        monkeypatch.setattr(manager_module, "psutil", None)
        manager.block_without_psutil = False
    if probe in {"arq_not_found", "arq_unknown", "timeout_arq_job"}:
        arq_status = {
            "arq_not_found": "not_found",
            "arq_unknown": "unknown",
            "timeout_arq_job": "in_progress",
        }[probe]
        monkeypatch.setattr(
            manager_module,
            "get_arq_job_statuses",
            lambda ids: {i: arq_status for i in ids},
        )
    task_timeouts = {
        "timeout_arq_job": {"reconcile": 1},
        "timeout_arq_cron": {"reconcile": {"arq_cron": 1}},
        "timeout_cli_run": {"reconcile": 1},
    }
    # CLI runs have no applicable ARQ timeout, so reconciliation stays fail-closed.
    TaskLogManager.get_running_task_names(
        task_timeouts=task_timeouts.get(probe, {})
    )
    with pytest.raises(TaskResourceBusyError):
        manager.create("replacement", resource_keys=("reconcile",))
    with factory() as session:
        assert (
            session.scalar(select(RemoteResourceOwnership)).status
            == expected_ownership_status
        )


@pytest.mark.parametrize(
    ("status", "expected_ownership_status"),
    [("queued", "released"), ("running", "quarantined")],
)
def test_stale_reconciliation_finalizes_remote_ownership(
    manager,
    postgres_schema,
    monkeypatch,
    status,
    expected_ownership_status,
):
    import fast_domain.invoke.manager as manager_module

    factory = sessionmaker(bind=postgres_schema)
    log_id = manager.create(
        "stale-remote",
        status=status,
        resource_keys=("stale-remote",),
        resource_policy="remote_fail_closed",
    )
    with factory.begin() as session:
        session.get(TaskLog, log_id).arq_job_id = "missing-job"

    monkeypatch.setattr(
        manager_module,
        "get_arq_job_statuses",
        lambda job_ids: {job_id: "not_found" for job_id in job_ids},
    )

    assert "stale-remote" not in TaskLogManager.get_running_task_names()
    with factory() as session:
        assert session.get(TaskLog, log_id).status == "error"
        assert (
            session.scalar(select(RemoteResourceOwnership)).status
            == expected_ownership_status
        )


@pytest.mark.parametrize(
    ("status", "expected_ownership_status"),
    [("queued", "released"), ("running", "quarantined")],
)
def test_stale_reconciliation_finalizes_ownership_without_autoflush(
    manager_no_autoflush,
    postgres_schema,
    monkeypatch,
    status,
    expected_ownership_status,
):
    import fast_domain.invoke.manager as manager_module

    factory = sessionmaker(bind=postgres_schema)
    log_id = manager_no_autoflush.create(
        "stale-no-autoflush",
        status=status,
        resource_keys=("stale-no-autoflush",),
        resource_policy="remote_fail_closed",
    )
    with factory.begin() as session:
        session.get(TaskLog, log_id).arq_job_id = "missing-job"

    monkeypatch.setattr(
        manager_module,
        "get_arq_job_statuses",
        lambda job_ids: {job_id: "not_found" for job_id in job_ids},
    )

    assert "stale-no-autoflush" not in TaskLogManager.get_running_task_names()
    with factory() as session:
        assert session.get(TaskLog, log_id).status == "error"
        assert (
            session.scalar(select(RemoteResourceOwnership)).status
            == expected_ownership_status
        )


def test_stale_reconciliation_skips_log_that_claimed_execution(
    manager, postgres_schema, monkeypatch
):
    import fast_domain.invoke.manager as manager_module

    factory = sessionmaker(bind=postgres_schema)
    log_id = manager.create(
        "stale-remote",
        status="queued",
        resource_keys=("stale-remote",),
        resource_policy="remote_fail_closed",
    )
    with factory.begin() as session:
        session.get(TaskLog, log_id).arq_job_id = "missing-job"

    def claim_then_report_not_found(job_ids):
        assert manager.mark_running(log_id) is True
        return {job_id: "not_found" for job_id in job_ids}

    monkeypatch.setattr(
        manager_module,
        "get_arq_job_statuses",
        claim_then_report_not_found,
    )

    TaskLogManager.get_running_task_names()

    with factory() as session:
        assert session.get(TaskLog, log_id).status == "running"
        assert session.scalar(select(RemoteResourceOwnership)).status == "held"


def test_migration_upgrade_downgrade_in_isolated_schema(postgres_schema):
    import importlib.util
    from pathlib import Path

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import inspect

    path = Path(
        "src/fast_domain/alembic/versions/"
        "aa2c4e6f8a0b_add_remote_resource_ownerships.py"
    )
    spec = importlib.util.spec_from_file_location("migration398", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with postgres_schema.begin() as connection:
        RemoteResourceRecoveryAudit.__table__.drop(connection)
        RemoteResourceOwnership.__table__.drop(connection)
        migration.op = Operations(MigrationContext.configure(connection))
        migration.upgrade()
        inspector = inspect(connection)
        for model in (RemoteResourceOwnership, RemoteResourceRecoveryAudit):
            actual = {
                column["name"] for column in inspector.get_columns(model.__tablename__)
            }
            assert actual == set(model.__table__.columns.keys())
        migration.downgrade()
        assert not inspect(connection).has_table("remote_resource_ownerships")
        assert not inspect(connection).has_table("remote_resource_recovery_audits")
        migration.upgrade()
    with sessionmaker(bind=postgres_schema).begin() as session:
        claim = RemoteResourceOwnershipService(session).acquire(["migrated"])[0]
        assert recover(RemoteResourceOwnershipService(session), claim)


def _delivery_in_process(url, schema, task_log_id, start, result):
    engine = create_engine(
        url,
        connect_args={
            "connect_timeout": 5,
            "options": f"-csearch_path={schema} -cstatement_timeout=10000",
        },
    )
    factory = sessionmaker(bind=engine)

    @contextmanager
    def transaction():
        with factory.begin() as session:
            yield session

    TaskLogManager._get_db_session = staticmethod(transaction)
    start.wait(10)
    result.put(TaskLogManager({}).mark_running(task_log_id))
    engine.dispose()


def test_separate_process_worker_deliveries_only_claim_once(manager, postgres_schema):
    log_id = manager.create(
        "delivery",
        status="queued",
        resource_keys=("delivery",),
        resource_policy="remote_fail_closed",
    )
    context = get_context("spawn")
    start, result = context.Event(), context.Queue()
    processes = [
        context.Process(
            target=_delivery_in_process,
            args=(POSTGRES_URL, postgres_schema.test_schema, log_id, start, result),
        )
        for _ in range(2)
    ]
    for process in processes:
        process.start()
    start.set()
    try:
        for process in processes:
            process.join(15)
            assert process.exitcode == 0
        assert sorted(result.get(timeout=2) for _ in processes) == [False, True]
    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join(5)


def _ownership_race_process(url, schema, mode, token, start, result):
    import fast_domain.invoke.remote_resources as remote_module
    from fast_domain.invoke.manager import TaskAlreadyRunningError

    engine = create_engine(
        url,
        connect_args={
            "connect_timeout": 5,
            "options": f"-csearch_path={schema} -cstatement_timeout=10000",
        },
    )
    factory = sessionmaker(bind=engine)
    remote_module._host_id = lambda: f"host-{os.getpid()}"

    @contextmanager
    def transaction():
        with factory.begin() as session:
            yield session

    TaskLogManager._get_db_session = staticmethod(transaction)
    start.wait(10)
    try:
        if mode == "legacy":
            TaskLogManager({"check_duplicate": False}).create(
                "legacy", resource_keys=("race",)
            )
            outcome = "acquired"
        else:
            with factory.begin() as session:
                service = RemoteResourceOwnershipService(session)
                if mode == "recover":
                    outcome = service.recover(
                        resource_key="race",
                        expected_token=token,
                        confirmed_stopped=True,
                        actor="race-operator",
                        reason="stopped",
                        evidence="verified",
                    )
                else:
                    service.acquire(["race"])
                    outcome = "acquired"
        result.put((mode, outcome))
    except (RemoteResourceBusyError, TaskAlreadyRunningError):
        result.put((mode, "busy"))
    finally:
        engine.dispose()


@pytest.mark.parametrize("modes", [("legacy", "remote"), ("recover", "remote")])
def test_recovery_and_mixed_policy_process_races(postgres_schema, modes):
    factory = sessionmaker(bind=postgres_schema)
    token = None
    if "recover" in modes:
        with factory.begin() as session:
            claim = RemoteResourceOwnershipService(session).acquire(["race"])[0]
            token = claim.token
    context = get_context("spawn")
    start, result = context.Event(), context.Queue()
    processes = [
        context.Process(
            target=_ownership_race_process,
            args=(
                POSTGRES_URL,
                postgres_schema.test_schema,
                mode,
                token,
                start,
                result,
            ),
        )
        for mode in modes
    ]
    for process in processes:
        process.start()
    start.set()
    try:
        for process in processes:
            process.join(15)
            assert process.exitcode == 0
        outcomes = dict(result.get(timeout=2) for _ in processes)
        if "legacy" in modes:
            assert sorted(outcomes.values()) == ["acquired", "busy"]
        else:
            assert outcomes["recover"] is True
            assert outcomes["remote"] in {"acquired", "busy"}
            with factory.begin() as session:
                service = RemoteResourceOwnershipService(session)
                if outcomes["remote"] == "busy":
                    service.acquire(["race"])
                assert service.release(claim) is False
                row = session.scalar(select(RemoteResourceOwnership))
                assert row.status == "held" and row.token != token
                assert (
                    session.scalar(select(RemoteResourceRecoveryAudit)).token == token
                )
    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join(5)
