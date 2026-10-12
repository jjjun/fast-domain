"""add asset license metadata

Revision ID: u5a7c9e1b3d6
Revises: t4f6a8c0e2d5
Create Date: 2026-08-31 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "u5a7c9e1b3d6"
down_revision: Union[str, None] = "t4f6a8c0e2d5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


asset_license_status = sa.Enum(
    "unknown",
    "needs_review",
    "approved",
    "restricted",
    "rejected",
    name="assetlicensestatus",
)


def upgrade() -> None:
    asset_license_status.create(op.get_bind(), checkfirst=True)
    op.add_column(
        "asset_items",
        sa.Column(
            "license_status",
            asset_license_status,
            nullable=False,
            server_default="unknown",
        ),
    )
    op.add_column(
        "asset_items",
        sa.Column("license_url", sa.String(length=512), nullable=False, server_default=""),
    )
    op.add_column(
        "asset_items",
        sa.Column("license_note", sa.Text(), nullable=False, server_default=""),
    )
    op.add_column(
        "asset_items",
        sa.Column("attribution", sa.Text(), nullable=False, server_default=""),
    )
    op.create_index(
        op.f("ix_asset_items_license_status"),
        "asset_items",
        ["license_status"],
    )
    op.alter_column("asset_items", "license_status", server_default=None)
    op.alter_column("asset_items", "license_url", server_default=None)
    op.alter_column("asset_items", "license_note", server_default=None)
    op.alter_column("asset_items", "attribution", server_default=None)


def downgrade() -> None:
    op.drop_index(op.f("ix_asset_items_license_status"), table_name="asset_items")
    op.drop_column("asset_items", "attribution")
    op.drop_column("asset_items", "license_note")
    op.drop_column("asset_items", "license_url")
    op.drop_column("asset_items", "license_status")
    asset_license_status.drop(op.get_bind(), checkfirst=True)
