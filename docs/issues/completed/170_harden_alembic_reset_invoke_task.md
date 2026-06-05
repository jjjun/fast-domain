---
id: 170
status: completed
priority: medium
created: 2026-06-05
completed: 2026-06-05
stage: done
origin: mine-py#0@28649b69
title: Harden repom.reset-migration invoke safety contract
---

# Issue #170: Harden repom.reset-migration invoke safety contract

## Problem

mine-py wants to remove its stale local Alembic reset script and rely on the
shared fast-domain invoke task instead.

The current `repom.reset-migration` task in
`src/fast_domain/tasks/repom/__init__.py` calls the repom Alembic reset
primitive, then creates a new initial migration and upgrades to head. That is a
valid development workflow, but it is destructive and currently has no explicit
execution guard or production-environment refusal.

fast-domain should harden the public invoke task contract while keeping the
lower-level reset primitive in repom.

## Proposed Solution

Harden the existing `repom.reset-migration` task only:

- Make it development-only.
- Add an `execute` option that defaults to `False`.
- When `execute` is not set, print the planned destructive steps and return
  without calling the repom reset primitive or Alembic commands.
- Refuse `prod` / `production` `config.exec_env` before any destructive work,
  even when `execute=True`.
- Update task help/docstring so `uv run invoke repom.reset-migration --help`
  makes the destructive behavior and `--execute` requirement clear.

Do not add a separate reset-only task in this issue. The existing task already
owns the downstream workflow that mine-py wants to use, and adding another task
would duplicate public surface before there is a concrete fast-domain need.

## Impact

- `src/fast_domain/tasks/repom/__init__.py`
- Unit tests for repom invoke tasks
- Optional invoke guide note if the task contract is documented there
- No changes to repom reset internals
- No runtime E2E impact

## Implementation Plan

1. Add one small private guard helper near `reset_migration` in
   `src/fast_domain/tasks/repom/__init__.py`.
2. Have the helper read `fast_domain.config.config.exec_env`, reject
   `prod` / `production`, and handle the default dry-run/refusal output.
3. Thread `execute=False` through `reset_migration()` and
   `_exec_reset_migration()`.
4. Keep the allowed execution sequence unchanged:
   `alembic_reset_main()`, `alembic revision --autogenerate`, then
   `alembic upgrade head`.
5. Keep guard and output logic in the helper so the task body does not duplicate
   environment checks or warning text.
6. Update the task docstring/help text with the development-only warning and
   `--execute` requirement.

## Test Plan

- Add unit tests that monkeypatch `alembic_reset_main` and use a fake invoke
  context:
  - default call does not reset or run Alembic commands
  - `execute=True` in a non-production env runs reset, revision, and upgrade
  - `execute=True` with `exec_env="prod"` refuses before any reset or command
- Run `uv run pytest tests/unit_tests/tasks -q`.
- Run `uv run invoke repom.reset-migration --help` and verify the warning and
  `--execute` option are visible.
- Run `uv run issuekit check-encoding` and `issuekit validate`.

## Related Resources

- Origin: `mine-py#0@28649b69`
- Incoming proposal: `docs/issues/incoming/adopted/mine_py__0__harden_alembic_reset_invoke_task.md`
- Current task: `src/fast_domain/tasks/repom/__init__.py`

## Handoff

- Summary: Added a dry-run-by-default execute guard for repom.reset-migration, production exec_env refusal, help text, and unit coverage for dry-run, execute, and prod refusal paths.
- Branch: `main`
- Commit: `260d7f2`

**Completed**: 2026-06-05

## Completion Notes

- Approved by codex.
- Verification: `Reviewed issue 170 implementation against the local issue scope. The existing repom.reset-migration task is hardened without adding a duplicate public task: it defaults to dry-run, requires --execute for destructive work, refuses prod/production exec_env before work, and keeps the reset/revision/upgrade sequence unchanged when allowed. Verified uv run pytest tests/unit_tests/tasks -q, uv run invoke repom.reset-migration --help, uv run issuekit check-encoding, and issuekit validate.`
