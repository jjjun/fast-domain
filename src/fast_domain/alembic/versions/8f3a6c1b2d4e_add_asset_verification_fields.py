"""add asset verification fields

Revision ID: 8f3a6c1b2d4e
Revises: da567bc9c62c
Create Date: 2026-03-17 16:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8f3a6c1b2d4e"
down_revision: Union[str, None] = "da567bc9c62c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


asset_verification_status = sa.Enum(
    "not_required",
    "pending",
    "verified",
    "mismatch",
    "verification_failed",
    name="assetverificationstatus",
)


def upgrade() -> None:
    asset_verification_status.create(op.get_bind(), checkfirst=True)
    op.add_column(
        "asset_items",
        sa.Column(
            "verification_status",
            asset_verification_status,
            nullable=False,
            server_default="not_required",
        ),
    )
    op.add_column("asset_items", sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "asset_items",
        sa.Column("verification_error", sa.Text(), nullable=False, server_default=""),
    )
    op.create_table(
        "asset_item_verification_logs",
        sa.Column("asset_item_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("client_metadata", sa.JSON(), nullable=False),
        sa.Column("verified_metadata", sa.JSON(), nullable=False),
        sa.Column("diff_metadata", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["asset_item_id"], ["asset_items.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_asset_item_verification_logs_asset_item_id"),
        "asset_item_verification_logs",
        ["asset_item_id"],
        unique=False,
    )
    op.alter_column("asset_items", "verification_status", server_default=None)
    op.alter_column("asset_items", "verification_error", server_default=None)


def downgrade() -> None:
    op.drop_index(
        op.f("ix_asset_item_verification_logs_asset_item_id"),
        table_name="asset_item_verification_logs",
    )
    op.drop_table("asset_item_verification_logs")
    op.drop_column("asset_items", "verification_error")
    op.drop_column("asset_items", "verified_at")
    op.drop_column("asset_items", "verification_status")
    asset_verification_status.drop(op.get_bind(), checkfirst=True)
