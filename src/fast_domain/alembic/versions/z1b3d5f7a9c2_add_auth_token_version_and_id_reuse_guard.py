"""add auth token_version and id reuse guard

Issue #387: a JWT issued to a user survived that user's deletion and could
authenticate as whichever account next received the same primary key, because
SQLite reuses a deleted row's rowid immediately. This migration closes both
halves of the fix:

- ``token_version`` is a random per-row marker embedded in issued JWTs and
  checked on every request; a hard delete removes the row outright, and any
  account created afterward gets a fresh random value, so a token minted
  before the delete can never match again.
- ``sqlite_autoincrement`` stops SQLite from reusing a deleted row's rowid at
  all, which requires recreating the table on that backend since SQLite has
  no ``ALTER TABLE`` for AUTOINCREMENT. This is a no-op table property on
  other backends, whose sequence-based id generation never reuses a deleted
  row's id.

Upgrade impact: every row that existed before this migration is backfilled
with its own random ``token_version`` (not a shared placeholder -- see below),
which does not match the (absent) claim on any access token issued before the
upgrade. Applying this migration therefore invalidates all previously issued
access tokens; every logged-in user is signed out and must log in again.

Revision ID: z1b3d5f7a9c2
Revises: y9e1c3a5f7b0
Create Date: 2026-09-07 00:00:00.000000

"""

import secrets
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "z1b3d5f7a9c2"
down_revision: Union[str, None] = "y9e1c3a5f7b0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    with op.batch_alter_table(
        "auth_users",
        recreate="always" if is_sqlite else "auto",
        table_kwargs={"sqlite_autoincrement": True} if is_sqlite else {},
    ) as batch_op:
        batch_op.add_column(
            sa.Column("token_version", sa.String(length=64), nullable=False, server_default="")
        )

    # The server_default above only exists to satisfy NOT NULL while every existing
    # row is still copied over with the same placeholder value. Give each row its own
    # random marker here, then drop the server_default below so a future insert that
    # omits the column fails loudly instead of silently minting a shared value.
    user_ids = [row[0] for row in bind.execute(sa.text("SELECT id FROM auth_users")).fetchall()]
    if user_ids:
        bind.execute(
            sa.text("UPDATE auth_users SET token_version = :token_version WHERE id = :id"),
            [{"id": user_id, "token_version": secrets.token_urlsafe(24)} for user_id in user_ids],
        )

    with op.batch_alter_table(
        "auth_users",
        recreate="always" if is_sqlite else "auto",
        table_kwargs={"sqlite_autoincrement": True} if is_sqlite else {},
    ) as batch_op:
        batch_op.alter_column("token_version", server_default=None)


def downgrade() -> None:
    bind = op.get_bind()
    is_sqlite = bind.dialect.name == "sqlite"

    with op.batch_alter_table(
        "auth_users",
        recreate="always" if is_sqlite else "auto",
        table_kwargs={"sqlite_autoincrement": False} if is_sqlite else {},
    ) as batch_op:
        batch_op.drop_column("token_version")
