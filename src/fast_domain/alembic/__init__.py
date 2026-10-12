"""Fast-domain's packaged Alembic migration namespace."""

from contextlib import redirect_stdout
from dataclasses import dataclass
from importlib.resources import files
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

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


__all__ = [
    "AlembicNamespace",
    "NAMESPACE",
    "alembic_config",
    "current",
    "heads",
    "upgrade",
]
