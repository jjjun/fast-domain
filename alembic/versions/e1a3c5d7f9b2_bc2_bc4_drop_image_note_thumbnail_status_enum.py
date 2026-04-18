"""BC-2/BC-4: drop asset_item_images.note, add thumbnail_sync_status enum

Revision ID: e1a3c5d7f9b2
Revises: a3e5c7f9b2d4, b1d5e7a9c3f4, c7e2a4f8d1b3
Create Date: 2026-04-18 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "e1a3c5d7f9b2"
down_revision: Union[str, tuple] = ("a3e5c7f9b2d4", "b1d5e7a9c3f4", "c7e2a4f8d1b3")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

thumbnail_sync_status_enum = sa.Enum(
    "none", "synced", "failed", "manual",
    name="thumbnailsyncstatus",
)


def upgrade() -> None:
    # BC-2: drop asset_item_images.note (orphaned column, note lives on asset_items base)
    op.drop_column("asset_item_images", "note")

    # BC-4: create enum type and alter thumbnail_sync_status column
    # PostgreSQL: create enum type first, then alter column
    # SQLite (test env): ALTER COLUMN is not supported, but tests use in-memory DB so
    # we handle it defensively with batch_alter_table
    thumbnail_sync_status_enum.create(op.get_bind(), checkfirst=True)
    with op.batch_alter_table("asset_item_youtubes") as batch_op:
        batch_op.alter_column(
            "thumbnail_sync_status",
            type_=thumbnail_sync_status_enum,
            existing_type=sa.String(20),
            existing_nullable=False,
            existing_server_default="none",
            postgresql_using="thumbnail_sync_status::thumbnailsyncstatus",
        )


def downgrade() -> None:
    # BC-4: revert thumbnail_sync_status back to String(20)
    with op.batch_alter_table("asset_item_youtubes") as batch_op:
        batch_op.alter_column(
            "thumbnail_sync_status",
            type_=sa.String(20),
            existing_type=thumbnail_sync_status_enum,
            existing_nullable=False,
            existing_server_default="none",
        )
    thumbnail_sync_status_enum.drop(op.get_bind(), checkfirst=True)

    # BC-2: restore asset_item_images.note
    op.add_column(
        "asset_item_images",
        sa.Column("note", sa.Text(), nullable=False, server_default=""),
    )
