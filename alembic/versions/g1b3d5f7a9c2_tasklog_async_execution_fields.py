"""tasklog async execution fields

Revision ID: g1b3d5f7a9c2
Revises: e1a3c5d7f9b2
Create Date: 2026-04-18 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = "g1b3d5f7a9c2"
down_revision: Union[str, None] = "e1a3c5d7f9b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_task_logs_table() -> bool:
    """task_logs テーブルは consumer project 側で作成されるため存在しない場合がある。"""
    bind = op.get_bind()
    inspector = inspect(bind)
    return inspector.has_table("task_logs")


def upgrade() -> None:
    if not _has_task_logs_table():
        return

    # Add new columns
    op.add_column(
        "task_logs",
        sa.Column(
            "status",
            sa.String(32),
            nullable=False,
            server_default="success",
        ),
    )
    op.add_column(
        "task_logs",
        sa.Column("arq_job_id", sa.String(255), nullable=True),
    )
    op.add_column(
        "task_logs",
        sa.Column("started_at", sa.DateTime(), nullable=True),
    )
    op.add_column(
        "task_logs",
        sa.Column("finished_at", sa.DateTime(), nullable=True),
    )

    # Migrate is_running data to status:
    # is_running=True → status='running'
    # is_running=False with error_type → status='error'
    # is_running=False without error_type → status='success'
    op.execute(
        "UPDATE task_logs SET status = 'running' WHERE is_running = true"
    )
    op.execute(
        "UPDATE task_logs SET status = 'error' "
        "WHERE is_running = false AND error_type != ''"
    )

    # Remove server_default after data migration
    op.alter_column("task_logs", "status", server_default=None)

    # Drop is_running column
    op.drop_column("task_logs", "is_running")


def downgrade() -> None:
    if not _has_task_logs_table():
        return

    # Re-add is_running column
    op.add_column(
        "task_logs",
        sa.Column(
            "is_running",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )

    # Migrate status back to is_running
    op.execute(
        "UPDATE task_logs SET is_running = true "
        "WHERE status IN ('queued', 'running')"
    )

    op.alter_column("task_logs", "is_running", server_default=None)

    # Drop new columns
    op.drop_column("task_logs", "finished_at")
    op.drop_column("task_logs", "started_at")
    op.drop_column("task_logs", "arq_job_id")
    op.drop_column("task_logs", "status")
