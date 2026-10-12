"""add auth oauth accounts

Revision ID: t4f6a8c0e2d5
Revises: s3f5a7c9e1b4
Create Date: 2026-07-30 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "t4f6a8c0e2d5"
down_revision: Union[str, None] = "s3f5a7c9e1b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "auth_oauth_accounts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["auth_users.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "provider",
            "subject",
            name="uq_auth_oauth_accounts_provider_subject",
        ),
    )
    op.create_index(
        "ix_auth_oauth_accounts_user_id",
        "auth_oauth_accounts",
        ["user_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_auth_oauth_accounts_user_id",
        table_name="auth_oauth_accounts",
    )
    op.drop_table("auth_oauth_accounts")
