"""add auth user profile fields

Revision ID: b1d5e7a9c3f4
Revises: 8f3a6c1b2d4e
Create Date: 2026-03-24 16:30:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b1d5e7a9c3f4"
down_revision: Union[str, None] = "8f3a6c1b2d4e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _derive_display_name(user_id: int, email: str | None) -> str:
    if email:
        local_part = email.split("@", 1)[0].strip()
        if local_part:
            return local_part[:100]
    return f"user-{user_id}"


def upgrade() -> None:
    op.add_column("auth_users", sa.Column("display_name", sa.String(length=100), nullable=True))
    op.add_column("auth_users", sa.Column("avatar_url", sa.String(length=500), nullable=True))

    bind = op.get_bind()
    auth_users = sa.table(
        "auth_users",
        sa.column("id", sa.Integer()),
        sa.column("email", sa.String(length=320)),
        sa.column("display_name", sa.String(length=100)),
    )

    rows = bind.execute(sa.select(auth_users.c.id, auth_users.c.email)).fetchall()
    for row in rows:
        bind.execute(
            auth_users.update()
            .where(auth_users.c.id == row.id)
            .values(display_name=_derive_display_name(row.id, row.email))
        )

    op.alter_column("auth_users", "display_name", existing_type=sa.String(length=100), nullable=False)


def downgrade() -> None:
    op.drop_column("auth_users", "avatar_url")
    op.drop_column("auth_users", "display_name")
