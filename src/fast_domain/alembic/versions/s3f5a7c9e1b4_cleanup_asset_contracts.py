"""clean up asset contracts

Revision ID: s3f5a7c9e1b4
Revises: r2e4f6a8c0b1
Create Date: 2026-07-25 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy import inspect

from alembic import op

revision: str = "s3f5a7c9e1b4"
down_revision: Union[str, None] = "r2e4f6a8c0b1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = inspect(op.get_bind())
    if inspector.has_table("asset_items"):
        op.execute("UPDATE asset_items SET source = 'legacy' WHERE TRIM(source) = ''")
    if inspector.has_table("asset_item_youtubes") and "downloaded_at" in {
        column["name"] for column in inspector.get_columns("asset_item_youtubes")
    }:
        op.drop_column("asset_item_youtubes", "downloaded_at")


def downgrade() -> None:
    inspector = inspect(op.get_bind())
    if inspector.has_table("asset_item_youtubes") and "downloaded_at" not in {
        column["name"] for column in inspector.get_columns("asset_item_youtubes")
    }:
        op.add_column(
            "asset_item_youtubes",
            sa.Column("downloaded_at", sa.DateTime(timezone=True), nullable=True),
        )
