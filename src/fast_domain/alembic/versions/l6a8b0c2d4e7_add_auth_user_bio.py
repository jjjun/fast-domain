"""add auth user bio

Revision ID: l6a8b0c2d4e7
Revises: k5f7a9c1d3e6
Create Date: 2026-04-28 00:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "l6a8b0c2d4e7"
down_revision: Union[str, None] = "k5f7a9c1d3e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("auth_users", sa.Column("bio", sa.String(length=1000), nullable=True))


def downgrade() -> None:
    op.drop_column("auth_users", "bio")
