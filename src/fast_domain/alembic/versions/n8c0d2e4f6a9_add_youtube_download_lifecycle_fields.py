"""add youtube download lifecycle fields

Revision ID: n8c0d2e4f6a9
Revises: m7b9c1d3e5f8
Create Date: 2026-04-30 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "n8c0d2e4f6a9"
down_revision: Union[str, None] = "m7b9c1d3e5f8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "asset_item_youtubes",
        sa.Column("download_task_log_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column("download_arq_job_id", sa.String(255), nullable=True),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column("download_requested_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column("download_started_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column("download_finished_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("asset_item_youtubes", "download_finished_at")
    op.drop_column("asset_item_youtubes", "download_started_at")
    op.drop_column("asset_item_youtubes", "download_requested_at")
    op.drop_column("asset_item_youtubes", "download_arq_job_id")
    op.drop_column("asset_item_youtubes", "download_task_log_id")
