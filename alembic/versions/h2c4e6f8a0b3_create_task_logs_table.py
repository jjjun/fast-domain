"""create task_logs table

Revision ID: h2c4e6f8a0b3
Revises: g1b3d5f7a9c2
Create Date: 2026-04-18 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = "h2c4e6f8a0b3"
down_revision: Union[str, None] = "g1b3d5f7a9c2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if inspector.has_table("task_logs"):
        return

    op.create_table(
        "task_logs",
        sa.Column("task_name", sa.String(255), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="success"),
        sa.Column("error_type", sa.String(255), nullable=False, server_default=""),
        sa.Column("message", sa.Text(), nullable=False, server_default=""),
        sa.Column("option_json", sa.JSON(), nullable=True),
        sa.Column("pid", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("arq_job_id", sa.String(255), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_task_logs_id"), "task_logs", ["id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_task_logs_id"), table_name="task_logs")
    op.drop_table("task_logs")
