"""add link site check and screenshot fields

Revision ID: i3d5f7b9c1e2
Revises: g1b3d5f7a9c2
Create Date: 2026-04-19 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "i3d5f7b9c1e2"
down_revision: Union[str, None] = "h2c4e6f8a0b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- Site Health Check fields ---
    op.add_column(
        "asset_item_links",
        sa.Column(
            "site_check_status",
            sa.String(20),
            nullable=False,
            server_default="unknown",
        ),
    )
    op.add_column(
        "asset_item_links",
        sa.Column("site_checked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "asset_item_links",
        sa.Column("site_check_http_status", sa.Integer(), nullable=True),
    )

    # --- Screenshot fields ---
    op.add_column(
        "asset_item_links",
        sa.Column("screenshot_storage_path", sa.String(512), nullable=True),
    )
    op.add_column(
        "asset_item_links",
        sa.Column("screenshot_synced_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "asset_item_links",
        sa.Column(
            "screenshot_sync_status",
            sa.String(20),
            nullable=False,
            server_default="none",
        ),
    )


def downgrade() -> None:
    op.drop_column("asset_item_links", "screenshot_sync_status")
    op.drop_column("asset_item_links", "screenshot_synced_at")
    op.drop_column("asset_item_links", "screenshot_storage_path")
    op.drop_column("asset_item_links", "site_check_http_status")
    op.drop_column("asset_item_links", "site_checked_at")
    op.drop_column("asset_item_links", "site_check_status")
