"""Tests for TaskLog query indexes."""

import importlib.util
from datetime import datetime, timezone
from pathlib import Path

import sqlalchemy as sa
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.orm import Session

from fast_domain.invoke.models import TaskLog, TaskStatus

EXPECTED_TASK_LOG_INDEXES = {
    "ix_task_logs_task_name_id": ["task_name", "id"],
    "ix_task_logs_status_task_name_id": ["status", "task_name", "id"],
    "ix_task_logs_created_at": ["created_at"],
}


def _load_index_migration():
    migration_path = (
        Path(__file__).resolve().parents[3]
        / "src"
        / "fast_domain"
        / "alembic"
        / "versions"
        / "p0e2f4a6b8c1_add_task_log_query_indexes.py"
    )
    spec = importlib.util.spec_from_file_location(
        "task_log_index_migration",
        migration_path,
    )
    migration = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(migration)
    return migration


def test_task_log_model_declares_query_indexes():
    indexes = {
        index.name: [column.name for column in index.columns]
        for index in TaskLog.__table__.indexes
    }

    for index_name, columns in EXPECTED_TASK_LOG_INDEXES.items():
        assert indexes[index_name] == columns


def test_task_log_index_migration_applies_to_existing_table():
    engine = create_engine("sqlite:///:memory:")
    metadata = sa.MetaData()
    sa.Table(
        "task_logs",
        metadata,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("task_name", sa.String(255), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    migration = _load_index_migration()

    with engine.begin() as connection:
        metadata.create_all(connection)
        context = MigrationContext.configure(connection)
        operations = Operations(context)

        original_op = migration.op
        migration.op = operations
        try:
            migration.upgrade()
            migration.upgrade()
        finally:
            migration.op = original_op

        indexes = {
            index["name"]: index["column_names"]
            for index in inspect(connection).get_indexes("task_logs")
        }

    for index_name, columns in EXPECTED_TASK_LOG_INDEXES.items():
        assert indexes[index_name] == columns


def test_latest_task_log_lookup_uses_task_name_id_index_on_sqlite():
    engine = create_engine("sqlite:///:memory:")
    TaskLog.__table__.create(engine)

    now = datetime.now(timezone.utc)
    with Session(engine) as session:
        session.add_all(
            [
                TaskLog(
                    task_name=f"other_task_{index}",
                    status=TaskStatus.success.value,
                    error_type="",
                    message="",
                    pid=0,
                    created_at=now,
                )
                for index in range(20)
            ]
        )
        session.add_all(
            [
                TaskLog(
                    task_name="target_task",
                    status=TaskStatus.running.value,
                    error_type="",
                    message="",
                    pid=0,
                    created_at=now,
                )
                for _ in range(3)
            ]
        )
        session.commit()

    statement = (
        select(TaskLog)
        .where(TaskLog.task_name == "target_task")
        .order_by(TaskLog.id.desc())
        .limit(1)
    )
    compiled = statement.compile(
        engine,
        compile_kwargs={"literal_binds": True},
    )

    with engine.connect() as connection:
        plan_rows = connection.execute(text(f"EXPLAIN QUERY PLAN {compiled}")).all()

    plan_details = " ".join(str(row[-1]) for row in plan_rows)
    assert "ix_task_logs_task_name_id" in plan_details
