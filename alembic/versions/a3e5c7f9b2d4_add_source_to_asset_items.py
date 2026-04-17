"""add source to asset_items

Revision ID: a3e5c7f9b2d4
Revises: f2c4b6d8e9a1
Create Date: 2026-04-17 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a3e5c7f9b2d4"
down_revision: Union[str, None] = "f2c4b6d8e9a1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "asset_items",
        sa.Column(
            "source",
            sa.String(128),
            nullable=False,
            server_default="",
        ),
    )
    op.alter_column("asset_items", "source", server_default=None)


def downgrade() -> None:
    op.drop_column("asset_items", "source")
