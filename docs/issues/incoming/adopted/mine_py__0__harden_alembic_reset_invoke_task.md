---
origin: mine-py#0@28649b69
to: fast-domain
reply_to: 
created: 2026-06-05
title: Harden Alembic reset invoke task
---

# Proposal: Harden Alembic reset invoke task

mine-py is cleaning up its old local Alembic reset script and wants to rely on the shared foundation boundary instead.

Current state observed from mine-py:

- repom owns the reset primitive: repom.scripts.alembic_reset and AlembicSetup.reset_migrations().
- fast-domain owns invoke exposure and mine-py can see uv run invoke repom.reset-migration.
- mine-py has a stale VS Code task that attempted to reset both dev and prod through a removed local script.

The existing fast-domain invoke task is useful, but it is destructive and currently appears to run without an explicit execute/confirmation guard. It also performs reset, autogenerate, and upgrade as one operation. That can be acceptable for development, but downstream projects need a safer public task contract before replacing local reset scripts.

Suggested scope:

1. Review fast_domain.tasks.repom reset_migration behavior and document that it is development-only.
2. Add a safety guard for destructive reset behavior, such as refusing production exec env by default and/or requiring an explicit execute/confirm option.
3. Consider exposing a reset-only invoke task if downstream projects need to clear Alembic state without immediately creating and applying a new initial migration.
4. Keep the lower-level reset primitive in repom; keep invoke task ownership in fast-domain.
5. Add help text/tests that make the destructive behavior and intended environment clear.

Verification ideas:

- uv run invoke repom.reset-migration --help shows the safety option(s) and development-only warning.
- A test or manual check verifies the task refuses EXEC_ENV=prod without the explicit guard.
- Existing migration tasks still work for normal alembic upgrade and rollback.
