"""add auth tenant

Revision ID: x8d0f2a4c6b9
Revises: w7c9e1b3d5f8
Create Date: 2026-09-04 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "x8d0f2a4c6b9"
down_revision: Union[str, None] = "w7c9e1b3d5f8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "auth_users",
        sa.Column("tenant", sa.String(length=50), nullable=False, server_default="default"),
    )
    op.drop_index(op.f("ix_auth_users_email"), table_name="auth_users")
    op.create_index(op.f("ix_auth_users_email"), "auth_users", ["email"], unique=False)
    op.create_unique_constraint(
        "uq_auth_users_tenant_email",
        "auth_users",
        ["tenant", "email"],
    )
    op.alter_column("auth_users", "tenant", server_default=None)

    op.add_column(
        "auth_oauth_accounts",
        sa.Column("tenant", sa.String(length=50), nullable=False, server_default="default"),
    )
    op.drop_constraint(
        "uq_auth_oauth_accounts_provider_subject",
        "auth_oauth_accounts",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_auth_oauth_accounts_tenant_provider_subject",
        "auth_oauth_accounts",
        ["tenant", "provider", "subject"],
    )
    op.alter_column("auth_oauth_accounts", "tenant", server_default=None)


def downgrade() -> None:
    bind = op.get_bind()
    duplicate_email = bind.execute(
        sa.text(
            "SELECT email FROM auth_users GROUP BY email HAVING COUNT(DISTINCT tenant) > 1 LIMIT 1"
        )
    ).first()
    if duplicate_email is not None:
        raise RuntimeError(
            "Cannot downgrade: auth_users has the same email across more than "
            "one tenant (for example "
            f"'{duplicate_email[0]}'). Rename or remove the duplicate "
            "account(s) in the non-default tenant before downgrading; "
            "downgrading would otherwise require dropping or merging rows."
        )

    op.drop_constraint(
        "uq_auth_oauth_accounts_tenant_provider_subject",
        "auth_oauth_accounts",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_auth_oauth_accounts_provider_subject",
        "auth_oauth_accounts",
        ["provider", "subject"],
    )
    op.drop_column("auth_oauth_accounts", "tenant")

    op.drop_constraint("uq_auth_users_tenant_email", "auth_users", type_="unique")
    op.drop_index(op.f("ix_auth_users_email"), table_name="auth_users")
    op.create_index(op.f("ix_auth_users_email"), "auth_users", ["email"], unique=True)
    op.drop_column("auth_users", "tenant")
