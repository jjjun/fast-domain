"""add youtube download progress fields

Revision ID: v6b8d0f2a4c7
Revises: u5a7c9e1b3d6
Create Date: 2026-09-02 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "v6b8d0f2a4c7"
down_revision: Union[str, None] = "u5a7c9e1b3d6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "asset_item_youtubes",
        sa.Column("download_progress_percent", sa.Float(), nullable=True),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column("download_progress_stage", sa.String(16), nullable=True),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column("download_progress_updated_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("asset_item_youtubes", "download_progress_updated_at")
    op.drop_column("asset_item_youtubes", "download_progress_stage")
    op.drop_column("asset_item_youtubes", "download_progress_percent")
