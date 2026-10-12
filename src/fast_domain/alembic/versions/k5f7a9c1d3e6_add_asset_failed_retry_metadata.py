"""add asset failed retry metadata

Revision ID: k5f7a9c1d3e6
Revises: j4e6f8a0b3c5
Create Date: 2026-04-25 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "k5f7a9c1d3e6"
down_revision: Union[str, None] = "j4e6f8a0b3c5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "asset_items",
        sa.Column("verification_attempted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "asset_items",
        sa.Column(
            "verification_retry_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "asset_items",
        sa.Column("verification_disabled_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "asset_items",
        sa.Column(
            "verification_disabled_reason",
            sa.Text(),
            nullable=False,
            server_default="",
        ),
    )

    op.add_column(
        "asset_item_links",
        sa.Column("site_check_attempted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "asset_item_links",
        sa.Column(
            "site_check_retry_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "asset_item_links",
        sa.Column("site_check_disabled_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "asset_item_links",
        sa.Column(
            "site_check_disabled_reason",
            sa.Text(),
            nullable=False,
            server_default="",
        ),
    )
    op.add_column(
        "asset_item_links",
        sa.Column("screenshot_attempted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "asset_item_links",
        sa.Column(
            "screenshot_retry_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "asset_item_links",
        sa.Column("screenshot_disabled_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "asset_item_links",
        sa.Column(
            "screenshot_disabled_reason",
            sa.Text(),
            nullable=False,
            server_default="",
        ),
    )

    op.add_column(
        "asset_item_youtubes",
        sa.Column("thumbnail_attempted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column(
            "thumbnail_retry_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column("thumbnail_disabled_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "asset_item_youtubes",
        sa.Column(
            "thumbnail_disabled_reason",
            sa.Text(),
            nullable=False,
            server_default="",
        ),
    )

    for table_name, column_name in [
        ("asset_items", "verification_retry_count"),
        ("asset_items", "verification_disabled_reason"),
        ("asset_item_links", "site_check_retry_count"),
        ("asset_item_links", "site_check_disabled_reason"),
        ("asset_item_links", "screenshot_retry_count"),
        ("asset_item_links", "screenshot_disabled_reason"),
        ("asset_item_youtubes", "thumbnail_retry_count"),
        ("asset_item_youtubes", "thumbnail_disabled_reason"),
    ]:
        op.alter_column(table_name, column_name, server_default=None)


def downgrade() -> None:
    op.drop_column("asset_item_youtubes", "thumbnail_disabled_reason")
    op.drop_column("asset_item_youtubes", "thumbnail_disabled_at")
    op.drop_column("asset_item_youtubes", "thumbnail_retry_count")
    op.drop_column("asset_item_youtubes", "thumbnail_attempted_at")

    op.drop_column("asset_item_links", "screenshot_disabled_reason")
    op.drop_column("asset_item_links", "screenshot_disabled_at")
    op.drop_column("asset_item_links", "screenshot_retry_count")
    op.drop_column("asset_item_links", "screenshot_attempted_at")
    op.drop_column("asset_item_links", "site_check_disabled_reason")
    op.drop_column("asset_item_links", "site_check_disabled_at")
    op.drop_column("asset_item_links", "site_check_retry_count")
    op.drop_column("asset_item_links", "site_check_attempted_at")

    op.drop_column("asset_items", "verification_disabled_reason")
    op.drop_column("asset_items", "verification_disabled_at")
    op.drop_column("asset_items", "verification_retry_count")
    op.drop_column("asset_items", "verification_attempted_at")
