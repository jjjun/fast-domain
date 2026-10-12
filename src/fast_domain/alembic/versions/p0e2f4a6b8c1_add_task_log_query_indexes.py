"""add task log query indexes

Revision ID: p0e2f4a6b8c1
Revises: o9d1e3f5a7b0
Create Date: 2026-07-04 00:00:00.000000

"""

from typing import Sequence, Union

from sqlalchemy import inspect

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "p0e2f4a6b8c1"
down_revision: Union[str, None] = "o9d1e3f5a7b0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TASK_LOG_INDEXES = {
    "ix_task_logs_task_name_id": ["task_name", "id"],
    "ix_task_logs_status_task_name_id": ["status", "task_name", "id"],
    "ix_task_logs_created_at": ["created_at"],
}


def _task_logs_index_names() -> set[str] | None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if not inspector.has_table("task_logs"):
        return None
    return {index["name"] for index in inspector.get_indexes("task_logs")}


def upgrade() -> None:
    existing_indexes = _task_logs_index_names()
    if existing_indexes is None:
        return

    for index_name, columns in _TASK_LOG_INDEXES.items():
        if index_name not in existing_indexes:
            op.create_index(index_name, "task_logs", columns)


def downgrade() -> None:
    existing_indexes = _task_logs_index_names()
    if existing_indexes is None:
        return

    for index_name in reversed(_TASK_LOG_INDEXES):
        if index_name in existing_indexes:
            op.drop_index(index_name, table_name="task_logs")
