from datetime import datetime, timedelta, timezone

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from repom.custom_types import UTCDateTime
from sqlalchemy import Column, DateTime, Integer, MetaData, Table, create_engine, select

from fast_domain.assets.models.asset_item import AssetItemModel
from fast_domain.assets.models.asset_item_job_log import AssetItemJobLogModel
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel
from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel
from fast_domain.auth.models import OAuthAccount
from fast_domain.errorlog.models import ErrorLog
from fast_domain.invoke.models import RemoteResourceOwnership, TaskLog


def _nullable_timezone_datetime_columns(models):
    columns = []
    for model in models:
        for column in model.__table__.columns:
            column_type = column.type
            if isinstance(column_type, UTCDateTime):
                column_type = column_type.impl
            if (
                column.nullable
                and isinstance(column_type, DateTime)
                and column_type.timezone
            ):
                columns.append(column)
    return columns


def test_nullable_model_timestamps_round_trip_as_utc_aware_on_sqlite():
    models = (
        AssetItemModel,
        AssetItemLinkModel,
        AssetItemYoutubeModel,
        AssetItemJobLogModel,
        TaskLog,
        RemoteResourceOwnership,
        OAuthAccount,
        ErrorLog,
    )
    timestamp_columns = _nullable_timezone_datetime_columns(models)

    assert len(timestamp_columns) == 25
    assert all(isinstance(column.type, UTCDateTime) for column in timestamp_columns)

    metadata = MetaData()
    table = Table(
        "nullable_timestamp_round_trip",
        metadata,
        Column("id", Integer, primary_key=True),
        *(
            Column(f"timestamp_{index}", column.type, nullable=True)
            for index, column in enumerate(timestamp_columns)
        ),
    )
    engine = create_engine("sqlite:///:memory:")
    original = datetime(2026, 10, 1, 12, 30, tzinfo=timezone(timedelta(hours=9)))
    expected = original.astimezone(timezone.utc)

    try:
        metadata.create_all(engine)
        with engine.begin() as connection:
            connection.execute(
                table.insert().values(
                    id=1,
                    **{
                        f"timestamp_{index}": original
                        for index in range(len(timestamp_columns))
                    },
                )
            )
            connection.execute(
                table.insert().values(
                    id=2,
                    **{
                        f"timestamp_{index}": None
                        for index in range(len(timestamp_columns))
                    },
                )
            )
            aware_row = connection.execute(
                select(table).where(table.c.id == 1)
            ).mappings().one()
            null_row = connection.execute(
                select(table).where(table.c.id == 2)
            ).mappings().one()

        for index in range(len(timestamp_columns)):
            value = aware_row[f"timestamp_{index}"]
            assert value == expected
            assert value.tzinfo is not None
            assert null_row[f"timestamp_{index}"] is None
    finally:
        engine.dispose()


def test_utc_datetime_has_no_alembic_schema_diff_on_sqlite():
    current_metadata = MetaData()
    Table(
        "utc_datetime_schema_check",
        current_metadata,
        Column("id", Integer, primary_key=True),
        Column("nullable_at", UTCDateTime, nullable=True),
    )
    previous_metadata = MetaData()
    Table(
        "utc_datetime_schema_check",
        previous_metadata,
        Column("id", Integer, primary_key=True),
        Column("nullable_at", DateTime(timezone=True), nullable=True),
    )
    engine = create_engine("sqlite:///:memory:")

    try:
        previous_metadata.create_all(engine)
        with engine.connect() as connection:
            context = MigrationContext.configure(connection)
            assert compare_metadata(context, current_metadata) == []
    finally:
        engine.dispose()
