"""add asset tag follow-up indexes

Revision ID: o9d1e3f5a7b0
Revises: n8c0d2e4f6a9
Create Date: 2026-05-02 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "o9d1e3f5a7b0"
down_revision: Union[str, None] = "n8c0d2e4f6a9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_asset_item_tag_links_item_tag",
        "asset_item_tag_links",
        ["asset_item_id", "asset_item_tag_id"],
    )
    op.create_index(
        "ix_asset_item_tag_links_tag_item",
        "asset_item_tag_links",
        ["asset_item_tag_id", "asset_item_id"],
    )
    op.create_index(
        "ix_asset_item_tags_lower_name",
        "asset_item_tags",
        [sa.text("lower(name)")],
    )


def downgrade() -> None:
    op.drop_index("ix_asset_item_tags_lower_name", table_name="asset_item_tags")
    op.drop_index("ix_asset_item_tag_links_tag_item", table_name="asset_item_tag_links")
    op.drop_index("ix_asset_item_tag_links_item_tag", table_name="asset_item_tag_links")
