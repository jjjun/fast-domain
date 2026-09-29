# Migrations Guide

This guide covers how fast-domain ships alembic revisions and how the
consuming server project (mine-py) applies them. Read it before adding a
migration or before writing a cross-project proposal about one.

## fast-domain Side

- Revisions live in `alembic/versions/`. The chain is linear; keep it that
  way (`uv run alembic heads` must print one head).
- Revision ids are 12 characters and follow the existing pattern: a prefix
  that advances alphabetically, then hex characters. Single-letter prefixes
  (one letter plus 11 hex, for example `u5a7c9e1b3d6` then `v6b8d0f2a4c7`)
  ran out at `z1b3d5f7a9c2`. The scheme continues with two-letter prefixes
  (two letters plus 10 hex), starting at `aa`; the current head is
  `aa2c4e6f8a0b`, so the next revision uses `ab` and so on. Match the import
  order of the previous file so `uv run ruff check` stays clean.
- Additive changes prefer nullable columns without server defaults. When a
  NOT NULL column needs a backfill, add it with a `server_default`, then
  drop the default in the same revision (see `u5a7c9e1b3d6`).
- pytest creates schema from SQLAlchemy metadata, not from alembic, so a
  missing or wrong migration is invisible to the unit and integration suites.
  The runtime E2E (`uv run e2e ...`) does hit the real database; run
  `uv run alembic upgrade head` on the local dev database first, otherwise
  inserts fail with `UndefinedColumnError`.
- State the new revision id in the issue completion summary. The consumer
  needs it to confirm the migration was picked up.

## Local alembic helpers (`fast_domain.alembic.manager`)

`fast_domain.alembic.manager` writes and manages the local, gitignored
`alembic.ini` for a checkout. It is not part of shipping revisions.

- `create_alembic_ini()` writes `alembic.ini` from the built-in template
  (`script_location = submod/repom/alembic`, `version_locations =
  %(here)s/alembic/versions`) and returns `False` without touching an existing
  file.
- `create_versions_dir()` creates the `version_locations` directory.
- `setup_alembic()` runs both for a fresh checkout and stops if `alembic.ini`
  already exists.
- `clear_versions_dir()` deletes **every file and subdirectory** in the
  `version_locations` directory. In this checkout that is `alembic/versions/`,
  which holds the shipped revisions, so do not call it here.

`scripts/setup_local_runtime.sh` (its `ensure_alembic_config` step) calls
`create_alembic_ini()` and `create_versions_dir()` before
`uv run invoke repom.migrate`.

`get_project_root()` resolves the root with `Path(__file__).resolve().parents[3]`
(the directory above `src/`). It therefore only works from a source checkout:
in an installed wheel it resolves to the directory above `site-packages`, not a
project root.

## Consumer Side (mine-py)

mine-py vendors this repository as `submod/fast-domain` and applies
fast-domain revisions **directly from the submodule checkout**. It does not
mirror them by hand.

- mine-py runs two alembic namespaces. `alembic.ini` covers mine-py's own
  `alembic/versions`. `alembic_fast_domain.ini` sets
  `version_locations = submod/fast-domain/alembic/versions` and
  `version_table = alembic_version_fast_domain`.
- The deploy path upgrades both namespaces:
  `uv run python -m mine_py.runtime_setup.cli db-migrate --execute`.
- Fresh mine-py databases replay mine-py's squashed baseline and then stamp
  the fast-domain namespace at the squash point
  (`FAST_DOMAIN_SQUASH_REVISION`, currently `s3f5a7c9e1b4`) without running
  it. Revisions after the squash point run normally. The single copy of
  `s3f5a7c9e1b4` that exists in mine-py's own `alembic/versions`
  (`d3f5a7c9e1b4_cleanup_asset_contracts`) is that stamp, not a mirroring
  precedent.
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
