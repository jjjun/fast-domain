"""add youtube thumbnail storage fields

Revision ID: c7e2a4f8d1b3
Revises: f2c4b6d8e9a1
Create Date: 2026-04-17 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c7e2a4f8d1b3"
down_revision: Union[str, None] = "f2c4b6d8e9a1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "asset_item_youtubes",
        sa.Column("thumbnail_storage_path", sa.String(512), nullable=True),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column("thumbnail_synced_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column(
            "thumbnail_sync_status",
            sa.String(20),
            nullable=False,
            server_default="none",
        ),
    )


def downgrade() -> None:
    op.drop_column("asset_item_youtubes", "thumbnail_sync_status")
    op.drop_column("asset_item_youtubes", "thumbnail_synced_at")
    op.drop_column("asset_item_youtubes", "thumbnail_storage_path")
