"""add asset visibility

Revision ID: f2c4b6d8e9a1
Revises: 8f3a6c1b2d4e
Create Date: 2026-03-30 18:20:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f2c4b6d8e9a1"
down_revision: Union[str, None] = "8f3a6c1b2d4e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


asset_visibility = sa.Enum(
    "public",
    "authenticated",
    "admin",
    name="assetvisibility",
)


def upgrade() -> None:
    asset_visibility.create(op.get_bind(), checkfirst=True)
    op.add_column(
        "asset_items",
        sa.Column(
            "visibility",
            asset_visibility,
            nullable=False,
            server_default="authenticated",
        ),
    )
    op.alter_column("asset_items", "visibility", server_default=None)


def downgrade() -> None:
    op.drop_column("asset_items", "visibility")
    asset_visibility.drop(op.get_bind(), checkfirst=True)
