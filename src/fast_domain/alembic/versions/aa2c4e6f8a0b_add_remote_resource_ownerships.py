"""add remote fail-closed resource ownership records

Revision ID: aa2c4e6f8a0b
Revises: z1b3d5f7a9c2
Create Date: 2026-09-20 00:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "aa2c4e6f8a0b"
down_revision: Union[str, None] = "z1b3d5f7a9c2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "remote_resource_ownerships",
        sa.Column("resource_key", sa.String(length=255), nullable=False),
        sa.Column("policy", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("token", sa.String(length=255), nullable=False),
        sa.Column("host_id", sa.String(length=255), nullable=False),
        sa.Column("pid", sa.Integer(), nullable=False),
        sa.Column("task_log_id", sa.Integer(), nullable=True),
        sa.Column("acquired_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("quarantine_reason", sa.Text(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("resource_key"),
    )
    op.create_index(
        "ix_remote_resource_ownerships_status",
        "remote_resource_ownerships",
        ["status"],
    )
    op.create_table(
        "remote_resource_recovery_audits",
        sa.Column("resource_key", sa.String(length=255), nullable=False),
        sa.Column("ownership_id", sa.Integer(), nullable=False),
        sa.Column("token", sa.String(length=255), nullable=False),
        sa.Column("actor", sa.String(length=255), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("evidence", sa.Text(), nullable=False),
        sa.Column("confirmed_stopped", sa.Boolean(), nullable=False),
        sa.Column("recovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("previous_host_id", sa.String(length=255), nullable=False),
        sa.Column("previous_pid", sa.Integer(), nullable=False),
        sa.Column("previous_task_log_id", sa.Integer(), nullable=True),
        sa.Column("previous_acquired_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("previous_status", sa.String(length=32), nullable=False),
        sa.Column("previous_policy", sa.String(length=64), nullable=False),
        sa.Column("previous_quarantine_reason", sa.Text(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["ownership_id"], ["remote_resource_ownerships.id"]),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("remote_resource_recovery_audits")
    op.drop_index("ix_remote_resource_ownerships_status", table_name="remote_resource_ownerships")
    op.drop_table("remote_resource_ownerships")
