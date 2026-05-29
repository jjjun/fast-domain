---
id: 164
status: completed
priority: medium
created: 2026-05-29
completed: 2026-05-29
title: Add local runtime setup script
---


# Issue #164: Add local runtime setup script

## Problem

Local PostgreSQL and Redis setup currently requires several separate commands
and implicit knowledge:

- generate PostgreSQL compose files
- start PostgreSQL and pgAdmin
- generate Redis compose files
- start Redis
- create `alembic.ini` when it is absent
- run database migrations
- confirm the runtime with `fast-domain-info`

During local verification, `repom.migrate` failed when `alembic.ini` was absent
because Alembic had no `script_location`. The fix was straightforward, but the
expected first-run path is not yet a single documented command.

## Proposed Solution

Add a local runtime setup script under `scripts/`, for example:

```bash
./scripts/setup_local_runtime.sh
```

The script should:

1. Run from the repository root.
2. Require `uv`.
3. Generate PostgreSQL Docker compose files.
4. Start PostgreSQL and pgAdmin through the existing invoke task.
5. Generate Redis Docker compose files.
6. Start Redis through the existing invoke task.
7. Ensure `alembic.ini` exists without overwriting an existing file.
8. Run `uv run invoke repom.migrate`.
9. Run `uv run fast-domain-info` as the final readiness check.

The script must not reset databases, remove volumes, or delete existing local
data. It should be safe to rerun.

## Impact

- New local setup script under `scripts/`
- Documentation for local PostgreSQL / Redis runtime setup
- First-run developer workflow for runtime E2E and API checks

## Implementation Plan

1. Add `scripts/setup_local_runtime.sh`.
2. Reuse existing invoke tasks for PostgreSQL and Redis management.
3. Use `fast_domain.alembic.manager` to create `alembic.ini` and the versions
   directory when needed.
4. Keep the script idempotent and non-destructive.
5. Document the script in the PostgreSQL / Redis / runtime E2E guides.
6. Mention how to stop containers after local checks.

## Test Plan

- `bash -n scripts/setup_local_runtime.sh`
- `./scripts/setup_local_runtime.sh`
- `uv run fast-domain-info`
- `uv run e2e --server-timeout 60 all`
- `uv run invoke repom.redis.stop`
- `uv run invoke repom.postgres.stop`
- `issuekit generate-indexes`
- `issuekit validate`

## Related Resources

- `docs/guides/postgres_docker.md`
- `docs/guides/arq/redis_docker.md`
- `docs/guides/assets/usage.md`
- `docs/guides/testing/assets_testing.md`
- `src/fast_domain/alembic/manager.py`
- `scripts/setup_asset_e2e_tools.sh`

**Completed**: 2026-05-29

## Completion Notes

- Added an idempotent local runtime setup script for PostgreSQL, Redis, Alembic, migrations, and runtime readiness; documented the new setup flow in runtime and E2E guides.
- Verification: `bash -n scripts/setup_local_runtime.sh; ./scripts/setup_local_runtime.sh; uv run e2e --server-timeout 60 all; uv run invoke repom.redis.stop; uv run invoke repom.postgres.stop; issuekit validate`
