# Migrations Guide

This guide covers how fast-domain ships alembic revisions and how the
consuming server project (mine-py) applies them. Read it before adding a
migration or before writing a cross-project proposal about one.

## fast-domain Side

The init revision creates only fast-domain tables and never drops tables it does not own, so a shared database is safe to upgrade from base.

- Revisions ship in `src/fast_domain/alembic/versions/`. The revision graph
  currently has one head (`ac4e6f8a0b2d`); preserve parent relationships when
  adding revisions and confirm `uv run invoke alembic.migrate` reports one head.
- Revision ids are 12 characters and follow the existing pattern: a prefix
  that advances alphabetically, then hex characters. Single-letter prefixes
  (one letter plus 11 hex, for example `u5a7c9e1b3d6` then `v6b8d0f2a4c7`)
  ran out at `z1b3d5f7a9c2`. The scheme continues with two-letter prefixes
  (two letters plus 10 hex), starting at `aa`; the current head is
  `ac4e6f8a0b2d`, so the next revision uses `ad` and so on. Match the import
  order of the previous file so `uv run ruff check` stays clean.
- Additive changes prefer nullable columns without server defaults. When a
  NOT NULL column needs a backfill, add it with a `server_default`, then
  drop the default in the same revision (see `u5a7c9e1b3d6`).
- pytest creates schema from SQLAlchemy metadata, not from alembic, so a
  missing or wrong migration is invisible to the unit and integration suites.
  The runtime E2E (`uv run e2e ...`) does hit the real database; run
  `uv run invoke alembic.migrate --execute` on the local dev database first,
  otherwise inserts fail with `UndefinedColumnError`.
- State the new revision id in the issue completion summary. The consumer
  needs it to confirm the migration was picked up.

## Local Alembic setup

The fast-domain config hook sets `alembic_script_location` on repom's config to
`repom:alembic`, using repom's packaged Alembic environment. Existing local
`alembic.ini` files from earlier setups must change their `script_location` to
`repom:alembic` and `version_locations` to
`%(here)s/src/fast_domain/alembic/versions`. In this checkout,
`scripts/setup_local_runtime.sh` initializes
the local config and then runs `uv run invoke alembic.migrate --execute`; that
task uses the packaged namespace and does not read `version_locations` from the
default ini. The `repom.migrate`, `repom.rollback`, `repom.alembic-setup`, and
`repom.reset-migration` tasks continue to operate on the default ini only. The
`uv run invoke repom.alembic-setup` task also runs
`alembic revision --autogenerate -m "init"` before applying migrations, so use
it only for a project that has no revisions yet. This checkout already has
Alembic revisions and should not be initialized with that task. Existing
`alembic.ini` files remain authoritative for those repom tasks.

## Namespace descriptor

`fast_domain.alembic.NAMESPACE` describes the packaged migration namespace.
Its `version_locations` path is resolved from the installed package resources,
and its `version_table` keeps this namespace's state separate from a consumer's
own migrations.

```python
from fast_domain.alembic import (
    NAMESPACE,
    alembic_config,
    current,
    heads,
    schema_drift,
    stamp,
    upgrade,
)

db_url = "postgresql+psycopg://user:password@localhost/database"
config = alembic_config(db_url)
print(NAMESPACE.name, NAMESPACE.version_table, NAMESPACE.version_locations)
print(current(db_url))
print(heads())

# After the consumer has applied its squashed baseline:
stamp(db_url, NAMESPACE.squash_revision)
upgrade(db_url)
print(schema_drift(db_url))
```

`alembic_config(db_url, *, script_location=None)` builds a repom-backed
Alembic config. The default script location is repom's packaged `repom:alembic`
environment. `upgrade` defaults to `head`, `current` returns the recorded
revision or `None`, and `heads` returns the namespace's script heads. The
`alembic.migrate` invoke task prints current state and heads by default; pass
`--execute` to upgrade the namespace.

`stamp(db_url, revision)` records a revision in the fast-domain version table
without applying its migrations. `schema_drift(db_url)` returns Alembic's
autogenerate differences for tables mapped by classes under `fast_domain.*`;
consumer tables and both namespaces' version tables are excluded. It raises
`RuntimeError` when the fast-domain namespace is not at its packaged heads, so
pending migrations are not reported as schema drift. Since the check compares
metadata directly instead of running the repom Alembic environment,
`pre_migration_hook` does not run for `schema_drift`.

## Consumer Side (mine-py)

mine-py vendors this repository as `submod/fast-domain` and applies
fast-domain revisions **directly from the submodule checkout**. It does not
mirror them by hand.

- mine-py runs two alembic namespaces. `alembic.ini` covers mine-py's own
  `alembic/versions`. `alembic_fast_domain.ini` sets
  `version_locations = submod/fast-domain/src/fast_domain/alembic/versions` and
  `version_table = alembic_version_fast_domain`.
- A consumer may instead read `fast_domain.alembic.NAMESPACE.version_locations`
  when building its env config. Revision ids and the squash stamp
  (`s3f5a7c9e1b4`) are unchanged.
- The deploy path upgrades both namespaces:
  `uv run python -m mine_py.runtime_setup.cli db-migrate --execute`.
- Fresh mine-py databases replay mine-py's squashed baseline and then stamp
  the fast-domain namespace at the squash point
  (`FAST_DOMAIN_SQUASH_REVISION`, currently `s3f5a7c9e1b4`) without running
  it. Revisions after the squash point run normally. The single copy of
  `s3f5a7c9e1b4` that exists in mine-py's own `alembic/versions`
  (`d3f5a7c9e1b4_cleanup_asset_contracts`) is that stamp, not a mirroring
  precedent.
- `ac4e6f8a0b2d` (fast-domain#549) aligns a database built only from the
  packaged revisions with the fast-domain models. Each step inspects the
  current state first, so it emits no DDL on databases that already match the
  models; a schema-only replica of mine-py dev was verified unchanged. Its
  downgrade is intentionally a no-op.
- `mine_py.scripts.check_migration_integrity` verifies that every
  fast-domain head is reachable from the stamp.
- Details: mine-py `docs/guides/development/alembic_guide.md`, section
  "Fast-Domain Migration Namespace".

## What a Proposal to mine-py Should Say

When a fast-domain change adds a revision, the mine-py proposal needs only:

1. bump `submod/fast-domain` to `<sha>`;
2. run `db-migrate --execute` on each host.

Do **not** ask mine-py for mirror migrations in its `alembic/versions`. A
mirror would apply the same DDL twice through the two namespaces and break
`alembic check`.

Source: mine-py proposal#790 (2026-09-02), adopted as fast-domain#343.
