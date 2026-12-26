# Migrations Guide

This guide covers how fast-domain ships alembic revisions and how the
downstream projects that consume fast-domain apply them. Read it before adding
a migration or before writing a cross-project proposal about one.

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
- pytest creates schema from SQLAlchemy metadata, not from alembic, so the
  default local run (`uv run pytest`) does not apply the packaged revisions as
  a chain. A revision runs locally only where a test calls its `upgrade()`
  directly, as `tests/unit_tests/invoke/test_tasklog_indexes.py` does for
  `p0e2f4a6b8c1`. The default run still checks two facts about the packaged
  revisions in `tests/unit_tests/test_alembic_namespace.py`: the number of
  revision files (`test_namespace_points_to_packaged_revisions`) and the id of
  the single head (`test_heads_lists_packaged_revision`). Both values are
  literals in the test.
- The same file has tests that run only when `FAST_DOMAIN_TEST_POSTGRES_URL` is
  set. The CI job "PostgreSQL integration" sets it and fails when one of them
  is skipped. Two of them upgrade an empty PostgreSQL schema to head with the
  packaged revisions: one asserts that `schema_drift()` reports no difference
  from the models, the other that the tables created are the tables of the
  fast-domain models. That job is where a model change without a matching
  revision, or a revision that produces a different schema, is detected.
- When you add a revision, update these in the same change: the file count and
  the head id in `tests/unit_tests/test_alembic_namespace.py`, and the head id
  in this guide (the first two items of this list). Also read
  `test_corrective_revision_emits_no_ddl_for_model_matched_postgres_schema` in
  that file, one of the tests that need the PostgreSQL URL: it stamps a schema
  built from the models at `ab3d5f7b9c10` and expects the upgrade to head to
  run no DDL.
- The runtime E2E (`uv run e2e ...`) does hit the real database; run
  `uv run invoke alembic.migrate --execute` on the local dev database first,
  otherwise inserts fail with `UndefinedColumnError`.
- State the new revision id in the issue completion summary. The consumer
  needs it to confirm the migration was picked up.

## Local Alembic setup

Two families of invoke tasks run Alembic in this repository. They take their
settings from different places and record the applied revision in different
version tables.

| Tasks | Settings | Version table |
| --- | --- | --- |
| `alembic.migrate` (`fast_domain.tasks.alembic`) | `fast_domain.alembic.NAMESPACE`. The task builds its own Alembic config and does not read the local `alembic.ini`. | `alembic_version_fast_domain` |
| `repom.migrate`, `repom.rollback`, `repom.alembic-setup`, `repom.reset-migration` (`fast_domain.tasks.repom`) | The local `alembic.ini` in the repository root. | The `version_table` option of that file, or `alembic_version` when the file does not set it. |

The local `alembic.ini` is not tracked by git. `repom.scripts.alembic_init.main()`
creates it when it does not exist; `scripts/setup_local_runtime.sh` and the
`repom.alembic-setup` task call it. The file is written from the values that
the fast-domain config hook sets on repom's config: `script_location` is
`repom:alembic` (repom's packaged Alembic environment) and `version_locations`
is `%(here)s/src/fast_domain/alembic/versions`. The hook sets no version table,
so the created file does not set `version_table`, and the `repom.*` tasks record
their state in `alembic_version`. `main()` leaves an existing `alembic.ini` as
it is: a file from an earlier setup needs the same `script_location` and
`version_locations` values.

Migrate a database of this repository with
`uv run invoke alembic.migrate --execute`. `scripts/setup_local_runtime.sh` uses
that task, and it records its state under the table name that `schema_drift()`
reads and that the downstream projects use for this namespace. Without
`--execute` the task prints the recorded revision and the heads.

With an `alembic.ini` that does not set `version_table`, which is what
`repom.scripts.alembic_init.main()` creates, do not use both families on one
database. Each then reads only its own version table, so a database that one
family migrated looks unmigrated to the other:

- After `repom.migrate`, `uv run invoke alembic.migrate` prints `Current: base`,
  and with `--execute` it starts from the first revision.
- After `alembic.migrate --execute`, `repom.migrate` finds no revision in
  `alembic_version` and starts from the first revision. `repom.rollback` does
  not see the applied revisions either, and the `alembic.*` family has no
  rollback task.

Do not run the other two `repom.*` tasks in this checkout.
`repom.alembic-setup` runs `alembic revision --autogenerate -m "init"` before it
applies migrations, so it is only for a project that has no revisions yet.
`repom.reset-migration --execute` drops the version table that the ini names
(`alembic_version` when the ini sets none) and deletes the revision files under
the `version_locations` of the ini, which here is the directory of the packaged
revisions.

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

## Consumer Side

A downstream project vendors this repository as a git submodule and applies
the packaged revisions **directly from that checkout**. It does not mirror them
by hand.

The downstream projects keep two alembic namespaces in one database: their own
revisions, recorded in `alembic_version`, and the fast-domain revisions,
recorded in `alembic_version_fast_domain`. When they migrate an existing
database, they upgrade the fast-domain namespace first. Two ways to reach the
packaged revisions are in use:

- Through the Python entry point. The project's own migration task calls
  `fast_domain.alembic.upgrade(db_url)` and then upgrades its own namespace. It
  needs no ini file for the fast-domain namespace, and a fresh database is
  upgraded from the init revision.
- Through a second ini file, as mine-py does. Its `alembic_fast_domain.ini`
  sets `version_locations` to
  `submod/fast-domain/src/fast_domain/alembic/versions` and `version_table` to
  `alembic_version_fast_domain`. Its deploy command
  `uv run python -m mine_py.runtime_setup.cli db-migrate --execute` runs
  `alembic upgrade head` with that file and then with its own `alembic.ini`.

A project that builds its Alembic config in code can take the directory and the
table name from `fast_domain.alembic.NAMESPACE` (`version_locations`,
`version_table`) instead of writing them into an ini file.

A fresh mine-py database is set up differently. mine-py replays its own
squashed baseline and then stamps the fast-domain namespace at the squash point
(`fast_domain.alembic.NAMESPACE.squash_revision`, currently `s3f5a7c9e1b4`)
without running it. Revisions after the squash point run normally.
`mine_py.scripts.check_migration_integrity` verifies that every fast-domain
head is reachable from the stamp. mine-py's own `alembic/versions` contains
`d3f5a7c9e1b4_cleanup_asset_contracts`, a copy of the squash-point revision
`s3f5a7c9e1b4`. It corresponds to that stamp and is not a precedent for
mirroring.

`ac4e6f8a0b2d` (fast-domain#549) aligns a database built only from the packaged
revisions with the fast-domain models. Each step inspects the current state
first, so it emits no DDL on databases that already match the models; a
schema-only replica of mine-py dev was verified unchanged. Its downgrade is
intentionally a no-op.

Details: mine-py `docs/guides/development/alembic_guide.md`, section
"Fast-Domain Migration Namespace".

## What a Proposal to a Consumer Should Say

When a fast-domain change adds a revision, the proposal to each consumer needs
only:

1. bump its fast-domain submodule to `<sha>`;
2. run its own migration command on each host (`db-migrate --execute` in
   mine-py).

Do **not** ask a consumer for mirror migrations in its own `alembic/versions`.
A mirror would apply the same DDL twice through the two namespaces and break
`alembic check`.

Source: mine-py proposal#790 (2026-09-02), adopted as fast-domain#343.
