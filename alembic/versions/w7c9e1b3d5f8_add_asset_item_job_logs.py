"""add asset_item_job_logs

Revision ID: w7c9e1b3d5f8
Revises: v6b8d0f2a4c7
Create Date: 2026-09-03 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "w7c9e1b3d5f8"
down_revision: Union[str, None] = "v6b8d0f2a4c7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "asset_item_job_logs",
        sa.Column("asset_item_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("task_log_id", sa.Integer(), nullable=True),
        sa.Column("detail", sa.JSON(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["asset_item_id"], ["asset_items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_asset_item_job_logs_asset_item_id"),
        "asset_item_job_logs",
        ["asset_item_id"],
        unique=False,
    )
    op.create_index(
        "ix_asset_item_job_logs_asset_item_id_id",
        "asset_item_job_logs",
        ["asset_item_id", "id"],
        unique=False,
    )
    op.create_index(
        "ix_asset_item_job_logs_kind_id",
        "asset_item_job_logs",
        ["kind", "id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_asset_item_job_logs_kind_id",
        table_name="asset_item_job_logs",
    )
    op.drop_index(
        "ix_asset_item_job_logs_asset_item_id_id",
        table_name="asset_item_job_logs",
    )
    op.drop_index(
        op.f("ix_asset_item_job_logs_asset_item_id"),
        table_name="asset_item_job_logs",
    )
    op.drop_table("asset_item_job_logs")
