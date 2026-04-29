"""add youtube download fields

Revision ID: m7b9c1d3e5f8
Revises: l6a8b0c2d4e7
Create Date: 2026-04-29 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "m7b9c1d3e5f8"
down_revision: Union[str, None] = "l6a8b0c2d4e7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "asset_item_youtubes",
        sa.Column("download_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column("download_mode", sa.String(32), nullable=False, server_default="normal"),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column("download_status", sa.String(32), nullable=False, server_default="none"),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column("download_storage_path", sa.String(512), nullable=True),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column("download_audio_storage_path", sa.String(512), nullable=True),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column("download_video_storage_path", sa.String(512), nullable=True),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column("downloaded_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column("download_attempted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column("download_retry_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column("download_disabled_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column("download_disabled_reason", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column("download_error", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column("download_size_bytes", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column("download_audio_size_bytes", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column("download_video_size_bytes", sa.Integer(), nullable=False, server_default="0"),
    )

    for column_name in [
        "download_requested",
        "download_mode",
        "download_status",
        "download_retry_count",
        "download_disabled_reason",
        "download_error",
        "download_size_bytes",
        "download_audio_size_bytes",
        "download_video_size_bytes",
    ]:
        op.alter_column("asset_item_youtubes", column_name, server_default=None)


def downgrade() -> None:
    op.drop_column("asset_item_youtubes", "download_video_size_bytes")
    op.drop_column("asset_item_youtubes", "download_audio_size_bytes")
    op.drop_column("asset_item_youtubes", "download_size_bytes")
    op.drop_column("asset_item_youtubes", "download_error")
    op.drop_column("asset_item_youtubes", "download_disabled_reason")
    op.drop_column("asset_item_youtubes", "download_disabled_at")
    op.drop_column("asset_item_youtubes", "download_retry_count")
    op.drop_column("asset_item_youtubes", "download_attempted_at")
    op.drop_column("asset_item_youtubes", "downloaded_at")
    op.drop_column("asset_item_youtubes", "download_video_storage_path")
    op.drop_column("asset_item_youtubes", "download_audio_storage_path")
    op.drop_column("asset_item_youtubes", "download_storage_path")
    op.drop_column("asset_item_youtubes", "download_status")
    op.drop_column("asset_item_youtubes", "download_mode")
    op.drop_column("asset_item_youtubes", "download_requested")
