"""tasklog started_at finished_at timezone aware

Revision ID: j4e6f8a0b3c5
Revises: i3d5f7b9c1e2
Create Date: 2026-04-22 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision: str = "j4e6f8a0b3c5"
down_revision: Union[str, None] = "i3d5f7b9c1e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_task_logs_table() -> bool:
    bind = op.get_bind()
    inspector = inspect(bind)
    return inspector.has_table("task_logs")


def upgrade() -> None:
    if not _has_task_logs_table():
        return

    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        # SQLite は TIMESTAMP WITH TIME ZONE を持たず ORM レベルで処理されるため不要
        return

    op.execute(
        "ALTER TABLE task_logs "
        "ALTER COLUMN started_at TYPE TIMESTAMP WITH TIME ZONE "
        "USING started_at AT TIME ZONE 'UTC'"
    )
    op.execute(
        "ALTER TABLE task_logs "
        "ALTER COLUMN finished_at TYPE TIMESTAMP WITH TIME ZONE "
        "USING finished_at AT TIME ZONE 'UTC'"
    )


def downgrade() -> None:
    if not _has_task_logs_table():
        return

    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute(
        "ALTER TABLE task_logs "
        "ALTER COLUMN started_at TYPE TIMESTAMP WITHOUT TIME ZONE "
        "USING started_at AT TIME ZONE 'UTC'"
    )
    op.execute(
        "ALTER TABLE task_logs "
        "ALTER COLUMN finished_at TYPE TIMESTAMP WITHOUT TIME ZONE "
        "USING finished_at AT TIME ZONE 'UTC'"
    )
