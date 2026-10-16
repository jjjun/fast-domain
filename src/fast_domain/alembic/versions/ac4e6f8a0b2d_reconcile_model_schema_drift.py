"""reconcile packaged schema with fast-domain models

Revision ID: ac4e6f8a0b2d
Revises: ab3d5f7b9c10
Create Date: 2026-10-16 00:00:00.000000

A database built only from the packaged revisions differed from the
models in 11 places (fast-domain#549). Every step inspects the current
state first, so this revision is a no-op on databases that already match
the models, such as consumers that built their schema from their own
baseline. The downgrade is intentionally a no-op.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "ac4e6f8a0b2d"
down_revision: Union[str, None] = "ab3d5f7b9c10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ASSET_ITEM_META_COMMENT = "Arbitrary asset metadata stored as JSON."
_ASSET_ITEM_TAG_LINK_COLUMNS = ["asset_item_id", "asset_item_tag_id"]
_SITE_CHECK_STATUS_VALUES = ["unknown", "ok", "redirect", "error", "timeout"]
_SCREENSHOT_SYNC_STATUS_VALUES = ["none", "synced", "failed", "manual"]


def _column_details(table_name: str, column_name: str) -> dict | None:
    inspector = inspect(op.get_bind())
    if not inspector.has_table(table_name):
        return None
    return next(
        (
            column
            for column in inspector.get_columns(table_name)
            if column["name"] == column_name
        ),
        None,
    )


def _rename_constraint(
    table_name: str, existing_name: str, new_name: str
) -> None:
    preparer = op.get_bind().dialect.identifier_preparer
    op.execute(
        sa.text(
            f"ALTER TABLE {preparer.quote(table_name)} RENAME CONSTRAINT "
            f"{preparer.quote(existing_name)} TO {preparer.quote(new_name)}"
        )
    )


def _set_unique_constraint_name(
    *, table_name: str, columns: list[str], constraint_name: str
) -> None:
    inspector = inspect(op.get_bind())
    if not inspector.has_table(table_name):
        return

    constraints = inspector.get_unique_constraints(table_name)
    named_constraint = next(
        (item for item in constraints if item["name"] == constraint_name), None
    )
    if named_constraint is not None:
        if named_constraint["column_names"] != columns:
            raise RuntimeError(
                f"Unique constraint {constraint_name!r} on {table_name!r} "
                "has unexpected columns."
            )
        return

    matching_constraint = next(
        (item for item in constraints if item["column_names"] == columns), None
    )
    if matching_constraint is not None:
        _rename_constraint(table_name, matching_constraint["name"], constraint_name)
        return

    op.create_unique_constraint(constraint_name, table_name, columns)


def _set_index(
    *, table_name: str, index_name: str, columns: list[str], present: bool
) -> None:
    inspector = inspect(op.get_bind())
    if not inspector.has_table(table_name):
        return

    indexes = {index["name"]: index for index in inspector.get_indexes(table_name)}
    index = indexes.get(index_name)
    if present:
        if index is None:
            op.create_index(index_name, table_name, columns)
        elif index["column_names"] != columns or index.get("unique", False):
            op.drop_index(index_name, table_name=table_name)
            op.create_index(index_name, table_name, columns)
    elif index is not None:
        op.drop_index(index_name, table_name=table_name)


def _set_nullable(
    *, table_name: str, column_name: str, nullable: bool
) -> None:
    column = _column_details(table_name, column_name)
    if column is None or column["nullable"] == nullable:
        return

    if not nullable:
        preparer = op.get_bind().dialect.identifier_preparer
        quoted_table = preparer.quote(table_name)
        quoted_column = preparer.quote(column_name)
        op.execute(
            sa.text(
                f"UPDATE {quoted_table} SET {quoted_column} = CURRENT_TIMESTAMP "
                f"WHERE {quoted_column} IS NULL"
            )
        )

    op.alter_column(
        table_name,
        column_name,
        existing_type=column["type"],
        existing_nullable=column["nullable"],
        nullable=nullable,
    )


def _set_meta_comment(comment: str | None) -> None:
    column = _column_details("asset_items", "meta")
    if column is None or column.get("comment") == comment:
        return

    op.alter_column(
        "asset_items",
        "meta",
        existing_type=column["type"],
        existing_nullable=column["nullable"],
        existing_comment=column.get("comment"),
        comment=comment,
    )


def _enum_default_value(column: dict, values: list[str]) -> str | None:
    default = column.get("default")
    if default is None:
        return None

    value = op.get_bind().scalar(sa.text(f"SELECT {default}::text"))
    if value not in values:
        raise RuntimeError(
            f"Column default {value!r} is not a valid value for the target enum."
        )
    return value


def _convert_to_native_enum(
    *, table_name: str, column_name: str, type_name: str, values: list[str]
) -> bool:
    column = _column_details(table_name, column_name)
    if column is None:
        return False

    current_type = column["type"]
    if (
        isinstance(current_type, postgresql.ENUM)
        and current_type.name == type_name
        and current_type.enums == values
    ):
        return False

    default_value = _enum_default_value(column, values)
    enum_type = postgresql.ENUM(*values, name=type_name, create_type=False)
    enum_type.create(op.get_bind(), checkfirst=True)

    if column.get("default") is not None:
        op.alter_column(
            table_name,
            column_name,
            existing_type=current_type,
            existing_nullable=column["nullable"],
            server_default=None,
        )

    op.alter_column(
        table_name,
        column_name,
        existing_type=current_type,
        existing_nullable=column["nullable"],
        type_=enum_type,
        postgresql_using=f'"{column_name}"::text::{type_name}',
    )

    if default_value is not None:
        op.alter_column(
            table_name,
            column_name,
            existing_type=enum_type,
            existing_nullable=column["nullable"],
            server_default=sa.text(f"'{default_value}'"),
        )
    return True


def _convert_to_varchar(
    *, table_name: str, column_name: str, length: int
) -> bool:
    column = _column_details(table_name, column_name)
    if column is None:
        return False

    current_type = column["type"]
    if isinstance(current_type, sa.String) and current_type.length == length:
        return False

    op.alter_column(
        table_name,
        column_name,
        existing_type=current_type,
        existing_nullable=column["nullable"],
        type_=sa.String(length=length),
        postgresql_using=f'"{column_name}"::varchar({length})',
    )
    return True


def _upgrade_postgresql() -> None:
    _convert_to_native_enum(
        table_name="asset_item_links",
        column_name="site_check_status",
        type_name="sitecheckstatus",
        values=_SITE_CHECK_STATUS_VALUES,
    )
    _convert_to_native_enum(
        table_name="asset_item_links",
        column_name="screenshot_sync_status",
        type_name="screenshotsyncstatus",
        values=_SCREENSHOT_SYNC_STATUS_VALUES,
    )
    _set_unique_constraint_name(
        table_name="asset_item_tag_links",
        columns=_ASSET_ITEM_TAG_LINK_COLUMNS,
        constraint_name="uq_asset_item_tag_link",
    )
    _convert_to_varchar(
        table_name="asset_item_youtubes",
        column_name="download_mode",
        length=10,
    )
    _convert_to_varchar(
        table_name="asset_item_youtubes",
        column_name="download_status",
        length=10,
    )
    _set_meta_comment(_ASSET_ITEM_META_COMMENT)
    _set_nullable(table_name="asset_items", column_name="created_at", nullable=False)
    _set_nullable(table_name="asset_items", column_name="updated_at", nullable=False)
    _set_index(
        table_name="asset_items",
        index_name="ix_asset_items_deleted_at",
        columns=["deleted_at"],
        present=True,
    )
    _set_index(
        table_name="task_logs",
        index_name="ix_task_logs_id",
        columns=["id"],
        present=False,
    )


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        _upgrade_postgresql()


def downgrade() -> None:
    # The upgrade only aligns a database with the models, and is a no-op on
    # databases that already match them (mine-py dev and production). The
    # previous revision does not need the old shapes, and reversing would
    # push model-matched databases out of line with the models, so there is
    # nothing to undo.
    pass
