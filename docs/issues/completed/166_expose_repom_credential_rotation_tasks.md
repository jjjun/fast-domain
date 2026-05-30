---
id: 166
status: completed
priority: high
created: 2026-05-30
completed: 2026-05-30
title: Expose repom credential rotation through fast-domain tasks
---


# Issue #166: Expose repom credential rotation through fast-domain tasks

## Problem

repom now owns data-preserving credential rotation for PostgreSQL, pgAdmin, and
Redis. fast-domain already exposes repom local infrastructure lifecycle helpers
as invoke tasks, but it does not expose the new credential rotation helpers or
document the fast-domain-specific runbook.

Changing `POSTGRES_USER`, `POSTGRES_PASSWORD`, `PGADMIN_DEFAULT_PASSWORD`, or
`REDIS_PASSWORD` only affects newly generated files and fresh volumes. Existing
PostgreSQL roles, pgAdmin users, and Redis runtime authentication require the
repom rotation helpers. Without fast-domain wrappers or docs, downstream
projects such as mine-py must either call repom commands directly or duplicate
generic infrastructure operations locally.

## Review Notes

The mine-py proposal is directionally correct: fast-domain should be the task
exposure layer, while repom remains the only owner of SQL, Docker, pgAdmin, and
Redis rotation mechanics.

For fast-domain, the scope should be narrower and safer than a generic project
wrapper:

- Keep the tasks CLI-only by default. Do not enable task API exposure or task
  tracking for password-bearing operations.
- Preserve repom's safe default: dry-run unless an explicit `execute` flag is
  provided.
- Mask secrets in all output and do not add fast-domain logging that records raw
  task parameters.
- Prefer repom helper APIs over shelling out to repom console scripts.
- Document that pgAdmin fallback recreation removes only pgAdmin UI state, not
  PostgreSQL data.

## Proposed Solution

Add thin fast-domain invoke tasks around the repom credential rotation helpers.
The wrappers should pass arguments through to repom and avoid duplicating SQL,
Docker, or Redis command construction.

Suggested task surface:

- `repom.postgres.rotate-credentials`
- `repom.pgadmin.rotate-password` or `repom.postgres.rotate-pgadmin-password`
- `repom.redis.rotate-password`

PostgreSQL wrapper requirements:

- Accept `new_password`, optional `current_user`, optional `current_password`,
  optional `new_user`, repeated or comma-separated `database`, repeated or
  comma-separated `schema`, and `execute`.
- Default to repom config values where repom supports them.
- Make password-only rotation and replacement-role rotation clear in dry-run
  output.
- Use `repom.postgres.credentials.PostgresCredentialRotationPlan` and
  `rotate_postgres_credentials()`.

pgAdmin wrapper requirements:

- Accept `new_password`, `execute`, `recreate_volume`, and
  `confirm_recreate_volume`.
- Use `repom.postgres.credentials.PgAdminCredentialRotationPlan`,
  `rotate_pgadmin_password()`, and `recreate_pgadmin_volume()`.
- Clearly state that the recreate-volume fallback does not remove PostgreSQL
  data.

Redis wrapper requirements:

- Accept `new_password`, optional `old_password`, and `execute`.
- Use `repom.redis.manage.rotate_password()` or the equivalent current repom
  helper.
- Preserve Redis config regeneration behavior supplied by repom so the new
  password survives restart.

Update fast-domain docs so operators know:

- Which fast-domain container names and ports are targeted.
- Which env or secret values must be changed before and after rotation.
- Which default database names should be passed for replacement-role grants:
  `fast_domain`, `fast_domain_dev`, and `fast_domain_test`.
- How to verify PostgreSQL login, pgAdmin login, Redis auth, and
  `uv run fast-domain-info` after rotation.

## Impact

- `src/fast_domain/tasks/repom/postgres.py`
- `src/fast_domain/tasks/repom/redis.py`
- Optional new `src/fast_domain/tasks/repom/pgadmin.py`
- `docs/guides/postgres_docker.md`
- `docs/guides/arq/redis_docker.md`
- `docs/guides/invoke/README.md` or a linked operations guide
- Unit tests for task wrappers and secret masking behavior

## Implementation Plan

1. Confirm the repom dependency in `submod/repom` includes
   `postgres_rotate_credentials`, `pgadmin_rotate_password`, and
   `redis_rotate_password` helper APIs.
2. Add focused unit tests that patch the repom rotation helpers and assert
   fast-domain passes through arguments, defaults to dry-run, and sets
   execution only when `execute=True`.
3. Implement the PostgreSQL and pgAdmin wrappers without enabling
   `track=True` or `api_enabled=True`.
4. Implement the Redis wrapper without enabling `track=True` or
   `api_enabled=True`.
5. Update the PostgreSQL, pgAdmin, Redis, and invoke docs with the fast-domain
   runbook and verification commands.
6. Verify task discovery includes the new task names through
   `uv run invoke --list`.

## Test Plan

- `uv run pytest tests/unit_tests/tasks -v`
- `uv run invoke --list`
- `uv run invoke repom.postgres.rotate-credentials --new-password sample`
- `uv run invoke repom.pgadmin.rotate-password --new-password sample` or the
  chosen pgAdmin task name
- `uv run invoke repom.redis.rotate-password --new-password sample`
- If Docker is available, manually verify rotation against initialized local
  PostgreSQL, pgAdmin, and Redis containers without deleting the PostgreSQL
  volume.
- `issuekit generate-indexes`
- `issuekit validate`

## Related Resources

- `C:/Users/jj/Desktop/workspace_main/projects/mine-py/docs/proposals/060_fast_domain_expose_repom_credential_rotation_tasks.md`
- `C:/Users/jj/Desktop/workspace_main/projects/repom/docs/proposals/005_fast_domain_adopt_infra_credential_rotation.md`
- `submod/repom/docs/issues/completed/076_infra_credential_rotation.md`
- `submod/repom/docs/guides/postgresql/credential_rotation.md`
- `submod/repom/docs/guides/redis/credential_rotation.md`

**Completed**: 2026-05-30

## Completion Notes

- Exposed repom credential rotation helpers as CLI-only fast-domain invoke tasks and documented PostgreSQL, pgAdmin, and Redis rotation runbooks.
- Verification: `uv run pytest tests/unit_tests/tasks -v; uv run ruff check src/fast_domain/tasks/repom tests/unit_tests/tasks/test_repom_credential_rotation_tasks.py; uv run invoke --list; dry-run rotation commands; issuekit validate`
