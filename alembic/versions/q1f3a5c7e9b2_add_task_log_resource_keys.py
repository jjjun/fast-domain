"""add task log resource keys

Revision ID: q1f3a5c7e9b2
Revises: p0e2f4a6b8c1
Create Date: 2026-07-17 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy import inspect

from alembic import op

revision: str = "q1f3a5c7e9b2"
down_revision: Union[str, None] = "p0e2f4a6b8c1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = inspect(op.get_bind())
    if not inspector.has_table("task_logs"):
        return
    if "resource_keys" not in {column["name"] for column in inspector.get_columns("task_logs")}:
        op.add_column(
            "task_logs",
            sa.Column("resource_keys", sa.JSON(), nullable=False, server_default="[]"),
        )


def downgrade() -> None:
    inspector = inspect(op.get_bind())
    if inspector.has_table("task_logs") and "resource_keys" in {
        column["name"] for column in inspector.get_columns("task_logs")
    }:
        op.drop_column("task_logs", "resource_keys")
