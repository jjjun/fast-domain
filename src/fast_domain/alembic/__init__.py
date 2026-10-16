"""Fast-domain's packaged Alembic migration namespace."""

from contextlib import redirect_stdout
from dataclasses import dataclass
from importlib.resources import files
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from repom.alembic import AlembicSetup
from repom.alembic.constants import SCRIPT_LOCATION
from repom.config import config as repom_config
from sqlalchemy import create_engine

from alembic import command


@dataclass(frozen=True)
class AlembicNamespace:
    """Metadata identifying one independently tracked migration namespace."""

    name: str
    version_table: str
    version_locations: Path
    squash_revision: str


NAMESPACE = AlembicNamespace(
    name="fast_domain",
    version_table="alembic_version_fast_domain",
    version_locations=Path(str(files(__package__).joinpath("versions"))),
    squash_revision="s3f5a7c9e1b4",
)


def alembic_config(db_url: str, *, script_location: str | None = None) -> Config:
    """Build an Alembic config for the packaged fast-domain revisions."""
    temporary_directory = TemporaryDirectory()
    setup = AlembicSetup(
        project_root=temporary_directory.name,
        db_url=db_url,
        script_location=(
            SCRIPT_LOCATION if script_location is None else script_location
        ),
        version_locations=str(NAMESPACE.version_locations),
        version_table=NAMESPACE.version_table,
    )
    with redirect_stdout(StringIO()):
        setup.create_alembic_ini()
    config = setup.get_alembic_config()
    config.attributes["fast_domain.alembic.temporary_directory"] = (
        temporary_directory
    )
    return config


def upgrade(db_url: str, revision: str = "head") -> None:
    """Upgrade the fast-domain namespace to the requested revision."""
    # repom's packaged env reads its URL from the shared config object.
    configured_db_url = repom_config.db_url
    repom_config.db_url = db_url
    try:
        command.upgrade(alembic_config(db_url), revision)
    finally:
        repom_config.db_url = configured_db_url


def stamp(db_url: str, revision: str) -> None:
    """Record a revision in the fast-domain namespace without applying it."""
    configured_db_url = repom_config.db_url
    repom_config.db_url = db_url
    try:
        command.stamp(alembic_config(db_url), revision)
    finally:
        repom_config.db_url = configured_db_url


def current(db_url: str) -> str | None:
    """Return the current revision in the fast-domain namespace, if any."""
    engine = create_engine(db_url)
    try:
        with engine.connect() as connection:
            context = MigrationContext.configure(
                connection,
                opts={"version_table": NAMESPACE.version_table},
            )
            return context.get_current_revision()
    finally:
        engine.dispose()


def heads() -> list[str]:
    """Return the script heads in the fast-domain namespace."""
    script = ScriptDirectory.from_config(alembic_config("sqlite://"))
    return script.get_heads()


def schema_drift(db_url: str) -> list:
    """Return schema differences for fast-domain-owned tables at the heads.

    This compares database metadata directly, so repom's pre_migration_hook
    does not run. The namespace must already be at all packaged migration
    heads; pending migrations raise RuntimeError instead of appearing as drift.
    """
    from repom.database import Base
    from repom.utility import load_models

    load_models(context="fast_domain_schema_drift", strict=True)

    head_revisions = sorted(heads())
    owned_tables = {
        table
        for mapper in Base.registry.mappers
        if mapper.class_.__module__.startswith("fast_domain.")
        for table in mapper.tables
    }
    owned_table_fullnames = {table.fullname for table in owned_tables}

    def include_name(name, type_, parent_names):
        if type_ != "table":
            return True
        return (
            parent_names.get("schema_qualified_table_name", name)
            in owned_table_fullnames
        )

    def include_object(object_, name, type_, reflected, compare_to):
        if type_ == "table":
            table = object_
        elif type_ in {
            "column",
            "index",
            "unique_constraint",
            "foreign_key_constraint",
            "check_constraint",
        }:
            table = object_.table
        else:
            return True

        if reflected:
            return table.fullname in owned_table_fullnames
        return table in owned_tables

    engine = create_engine(db_url)
    try:
        with engine.connect() as connection:
            context = MigrationContext.configure(
                connection,
                opts={
                    "version_table": NAMESPACE.version_table,
                    "include_name": include_name,
                    "include_object": include_object,
                },
            )
            # Compare every recorded head so a database at only one of
            # several branch heads is still treated as out of date.
            current_revisions = sorted(context.get_current_heads())
            if current_revisions != head_revisions:
                raise RuntimeError(
                    "Fast-domain schema drift check requires the namespace at "
                    f"its heads; current revisions are {current_revisions!r}, "
                    f"head revisions are {head_revisions!r}."
                )
            return compare_metadata(context, Base.metadata)
    finally:
        engine.dispose()


__all__ = [
    "AlembicNamespace",
    "NAMESPACE",
    "alembic_config",
    "current",
    "heads",
    "schema_drift",
    "stamp",
    "upgrade",
]
