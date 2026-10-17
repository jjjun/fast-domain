import os
from uuid import uuid4

import pytest
from repom.config import config as repom_config
from sqlalchemy import create_engine, event, inspect
from sqlalchemy.engine import Engine, make_url

import fast_domain.tasks.alembic as alembic_tasks
from fast_domain.alembic import (
    NAMESPACE,
    alembic_config,
    current,
    heads,
    schema_drift,
    stamp,
)
from fast_domain.tasks.alembic import migrate

_SCHEMA_MODEL_LOCATIONS = [
    "fast_domain.auth",
    "fast_domain.invoke",
    "fast_domain.assets.models",
    "fast_domain.errorlog",
]
_FAST_DOMAIN_TEST_POSTGRES_URL = os.environ.get(
    "FAST_DOMAIN_TEST_POSTGRES_URL"
)


def _load_schema_models(monkeypatch):
    from repom.database import Base
    from repom.utility import load_models

    monkeypatch.setattr(
        repom_config, "model_locations", _SCHEMA_MODEL_LOCATIONS.copy()
    )
    load_models(context="fast_domain_schema_drift_test", strict=True)
    return Base


def _owned_tables(base):
    return {
        table
        for mapper in base.registry.mappers
        if mapper.class_.__module__.startswith("fast_domain.")
        for table in mapper.tables
    }


def _sqlite_url(tmp_path):
    return f"sqlite:///{(tmp_path / 'namespace.db').as_posix()}"


def _create_stamped_schema(db_url, base):
    engine = create_engine(db_url)
    try:
        base.metadata.create_all(engine, tables=list(_owned_tables(base)))
    finally:
        engine.dispose()
    stamp(db_url, heads()[0])


def test_namespace_points_to_packaged_revisions():
    assert NAMESPACE.name == "fast_domain"
    assert NAMESPACE.version_table == "alembic_version_fast_domain"
    assert NAMESPACE.squash_revision == "s3f5a7c9e1b4"
    assert NAMESPACE.version_locations.is_dir()
    assert len(
        [
            path
            for path in NAMESPACE.version_locations.glob("*.py")
            if path.name != "__init__.py"
        ]
    ) == 30


def test_init_revision_does_not_drop_tables():
    init_revision = (
        NAMESPACE.version_locations / "da567bc9c62c_init.py"
    ).read_text(encoding="utf-8")

    assert "DROP TABLE" not in init_revision


def test_alembic_config_uses_namespace_settings(capsys):
    config = alembic_config("sqlite:///:memory:")

    assert config.get_main_option("script_location") == "repom:alembic"
    assert config.get_main_option("version_table") == NAMESPACE.version_table
    assert config.get_version_locations_list() == [str(NAMESPACE.version_locations)]
    assert capsys.readouterr().out == ""


def test_heads_lists_packaged_revision():
    assert heads() == ["ac4e6f8a0b2d"]


def test_migrate_task_dry_run_prints_current_and_heads(monkeypatch, capsys):
    monkeypatch.setattr(alembic_tasks, "current", lambda db_url: "revision")
    monkeypatch.setattr(alembic_tasks, "heads", lambda: ["head"])

    migrate.body(None)

    assert capsys.readouterr().out == "Current: revision\nHeads: head\n"


def test_migrate_task_execute_upgrades_requested_revision(monkeypatch):
    calls = []
    monkeypatch.setattr(
        alembic_tasks,
        "upgrade",
        lambda db_url, revision: calls.append((db_url, revision)),
    )

    migrate.body(None, execute=True, revision="target")

    assert calls == [(repom_config.db_url, "target")]


def test_stamp_records_requested_revision_in_namespace(tmp_path, monkeypatch):
    _load_schema_models(monkeypatch)
    db_url = _sqlite_url(tmp_path)

    stamp(db_url, NAMESPACE.squash_revision)

    assert current(db_url) == NAMESPACE.squash_revision
    engine = create_engine(db_url)
    try:
        assert NAMESPACE.version_table in inspect(engine).get_table_names()
    finally:
        engine.dispose()


def test_schema_drift_returns_empty_for_metadata_created_head_schema(
    tmp_path, monkeypatch
):
    base = _load_schema_models(monkeypatch)
    db_url = _sqlite_url(tmp_path)
    _create_stamped_schema(db_url, base)

    assert schema_drift(db_url) == []


def test_schema_drift_reports_missing_fast_domain_column(tmp_path, monkeypatch):
    base = _load_schema_models(monkeypatch)
    db_url = _sqlite_url(tmp_path)
    _create_stamped_schema(db_url, base)

    table_name = "auth_user_capabilities"
    column_name = "value"
    engine = create_engine(db_url)
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                f'ALTER TABLE "{table_name}" DROP COLUMN "{column_name}"'
            )
    finally:
        engine.dispose()

    differences = schema_drift(db_url)

    assert any(
        difference[0] == "add_column"
        and difference[2] == table_name
        and difference[3].name == column_name
        for difference in differences
    )


def test_schema_drift_reports_missing_fast_domain_index(tmp_path, monkeypatch):
    base = _load_schema_models(monkeypatch)
    db_url = _sqlite_url(tmp_path)
    _create_stamped_schema(db_url, base)

    index = next(iter(base.metadata.tables["asset_item_tag_links"].indexes))
    engine = create_engine(db_url)
    try:
        index.drop(engine)
    finally:
        engine.dispose()

    differences = schema_drift(db_url)

    assert any(
        difference[0] == "add_index" and difference[1].name == index.name
        for difference in differences
    )


def test_schema_drift_ignores_non_fast_domain_tables_and_models(
    tmp_path, monkeypatch
):
    base = _load_schema_models(monkeypatch)
    from tests.fixtures.test_models.product import Product

    db_url = _sqlite_url(tmp_path)
    _create_stamped_schema(db_url, base)

    engine = create_engine(db_url)
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE products (id INTEGER PRIMARY KEY, "
                "name VARCHAR(100) NOT NULL)"
            )
            connection.exec_driver_sql(
                "CREATE TABLE consumer_only (id INTEGER PRIMARY KEY)"
            )
            connection.exec_driver_sql(
                "CREATE TABLE alembic_version "
                "(version_num VARCHAR(32) NOT NULL)"
            )
        assert "price" in Product.__table__.c
        assert "price" not in {
            column["name"] for column in inspect(engine).get_columns("products")
        }
    finally:
        engine.dispose()

    assert schema_drift(db_url) == []


def test_schema_drift_rejects_namespace_below_head(tmp_path, monkeypatch):
    _load_schema_models(monkeypatch)
    db_url = _sqlite_url(tmp_path)
    stamp(db_url, NAMESPACE.squash_revision)

    with pytest.raises(RuntimeError) as exc_info:
        schema_drift(db_url)

    assert NAMESPACE.squash_revision in str(exc_info.value)
    assert heads()[0] in str(exc_info.value)


_requires_postgres = pytest.mark.skipif(
    not _FAST_DOMAIN_TEST_POSTGRES_URL,
    reason="FAST_DOMAIN_TEST_POSTGRES_URL is not configured",
)


@pytest.fixture
def upgraded_postgres_schema(monkeypatch):
    """Upgrade a throwaway PostgreSQL schema to head with the packaged chain."""
    base = _load_schema_models(monkeypatch)
    postgres_url = make_url(_FAST_DOMAIN_TEST_POSTGRES_URL)
    schema_name = f"fast_domain_test_{uuid4().hex}"
    admin_engine = create_engine(postgres_url)
    try:
        with admin_engine.begin() as connection:
            connection.exec_driver_sql(f'CREATE SCHEMA "{schema_name}"')

        query = dict(postgres_url.query)
        query["options"] = f"-csearch_path={schema_name}"
        schema_url = postgres_url.set(query=query).render_as_string(
            hide_password=False
        )
        try:
            from fast_domain.alembic import upgrade

            upgrade(schema_url)
            yield base, schema_url
        finally:
            with admin_engine.begin() as connection:
                connection.exec_driver_sql(
                    f'DROP SCHEMA "{schema_name}" CASCADE'
                )
    finally:
        admin_engine.dispose()


@pytest.fixture
def model_matched_postgres_schema(monkeypatch):
    """Create a model-built PostgreSQL schema stamped at the previous head."""
    base = _load_schema_models(monkeypatch)
    postgres_url = make_url(_FAST_DOMAIN_TEST_POSTGRES_URL)
    schema_name = f"fast_domain_model_test_{uuid4().hex}"
    admin_engine = create_engine(postgres_url)
    try:
        with admin_engine.begin() as connection:
            connection.exec_driver_sql(f'CREATE SCHEMA "{schema_name}"')

        query = dict(postgres_url.query)
        query["options"] = f"-csearch_path={schema_name}"
        schema_url = postgres_url.set(query=query).render_as_string(
            hide_password=False
        )
        schema_engine = create_engine(schema_url)
        try:
            base.metadata.create_all(
                schema_engine, tables=list(_owned_tables(base))
            )
        finally:
            schema_engine.dispose()
        stamp(schema_url, "ab3d5f7b9c10")
        yield base, schema_url
    finally:
        with admin_engine.begin() as connection:
            connection.exec_driver_sql(f'DROP SCHEMA "{schema_name}" CASCADE')
        admin_engine.dispose()


@pytest.mark.allow_network
@_requires_postgres
def test_owned_table_set_matches_tables_created_by_packaged_revisions(
    upgraded_postgres_schema,
):
    base, schema_url = upgraded_postgres_schema
    schema_engine = create_engine(schema_url)
    try:
        created_table_names = {
            name
            for name in inspect(schema_engine).get_table_names()
            if not name.startswith("alembic_version")
        }
    finally:
        schema_engine.dispose()
    owned_table_names = {table.name for table in _owned_tables(base)}

    assert owned_table_names == created_table_names
    assert isinstance(schema_drift(schema_url), list)


@pytest.mark.allow_network
@_requires_postgres
def test_packaged_revisions_have_no_schema_drift_on_postgres(
    upgraded_postgres_schema,
):
    _base, schema_url = upgraded_postgres_schema

    assert schema_drift(schema_url) == []


@pytest.mark.allow_network
@_requires_postgres
def test_corrective_revision_emits_no_ddl_for_model_matched_postgres_schema(
    model_matched_postgres_schema,
):
    _base, schema_url = model_matched_postgres_schema
    target_url = make_url(schema_url)
    ddl_statements = []

    def capture_ddl(connection, _cursor, statement, _parameters, _context, _executemany):
        if connection.engine.url != target_url:
            return
        if statement.lstrip().upper().startswith(
            ("ALTER ", "CREATE ", "DROP ", "COMMENT ")
        ):
            ddl_statements.append(statement)

    event.listen(Engine, "before_cursor_execute", capture_ddl)
    try:
        from fast_domain.alembic import upgrade

        upgrade(schema_url)
    finally:
        event.remove(Engine, "before_cursor_execute", capture_ddl)

    assert ddl_statements == []
    assert current(schema_url) == heads()[0]
    assert schema_drift(schema_url) == []
