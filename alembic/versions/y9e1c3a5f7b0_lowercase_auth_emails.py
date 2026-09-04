"""lowercase auth emails

Revision ID: y9e1c3a5f7b0
Revises: x8d0f2a4c6b9
Create Date: 2026-09-05 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "y9e1c3a5f7b0"
down_revision: Union[str, None] = "x8d0f2a4c6b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    collision = bind.execute(
        sa.text(
            "SELECT tenant, lower(email) FROM auth_users "
            "GROUP BY tenant, lower(email) HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).first()
    if collision is not None:
        raise RuntimeError(
            "Cannot lowercase auth_users.email: tenant "
            f"'{collision[0]}' already has more than one account whose "
            f"email lowercases to '{collision[1]}'. Rename or remove the "
            "colliding account(s) before running this migration."
        )

    op.execute("UPDATE auth_users SET email = lower(email)")
    op.execute("UPDATE auth_oauth_accounts SET email = lower(email)")


def downgrade() -> None:
    # Lowercased email values remain valid rows for the previous revision;
    # there is no schema change to reverse.
    pass
