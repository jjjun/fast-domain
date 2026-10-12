"""Invoke tasks for the packaged fast-domain migration namespace."""

from repom.config import config as repom_config

from fast_domain.alembic import current, heads, upgrade
from fast_domain.invoke import task


@task(
    help={
        "execute": "Apply migrations instead of printing the namespace status.",
        "revision": "Target revision to apply when --execute is set (default: head).",
    }
)
def migrate(c, execute=False, revision="head"):
    """Show or apply migrations in the fast-domain namespace."""
    if execute:
        upgrade(repom_config.db_url, revision)
        return

    current_revision = current(repom_config.db_url)
    print(f"Current: {current_revision or 'base'}")
    print(f"Heads: {', '.join(heads())}")
