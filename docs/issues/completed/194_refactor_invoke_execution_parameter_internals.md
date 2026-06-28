---
id: 194
status: completed
priority: medium
created: 2026-06-28
completed: 2026-06-28
stage: done
title: Refactor invoke execution parameter internals
---

# Issue #194: Refactor invoke execution parameter internals

## Problem

Parameterized invoke task execution now has three execution paths:

- API sync and async execution
- `arq_cron.parameters`
- `arq_random.parameters`

The current implementation is functional, but a few small internal seams can
grow into duplication:

- Cron and random schedule registration both normalize scheduled parameters by
  manually reading `schedule.get("parameters")`.
- The random scheduled runner accepts both `kwargs` and `parameters`, even
  though the current planner enqueues `kwargs`.
- `normalize_task_execution_parameters()` extracts task parameter metadata on
  every call. This is acceptable for the current workload, but the boundary
  should be kept explicit if more high-frequency execution paths are added.

## Proposed Solution

Keep the public API contract unchanged and refactor only the internal helper
boundaries around execution parameters.

Introduce a small helper for scheduled invoke parameters, such as
`normalize_scheduled_task_parameters(task_obj, schedule_metadata, schedule_name)`
or an equivalent local helper in the arq bridge. Use it from both cron and
random registration.

Review the random runner compatibility alias:

- If no current tests, docs, or queued-job contract require `parameters`, remove
  the alias and accept only `kwargs`.
- If retaining the alias is safer for Redis deferred jobs, keep it but document
  the reason in a focused comment and test the behavior explicitly.

Do not add a broad registry cache unless the implementation can keep invalidation
simple. If a helper accepts precomputed allowed parameter names, keep it optional
and covered by tests.

## Impact

- `src/fast_domain/invoke/execution_parameters.py`
- `src/fast_domain/arq/invoke_bridge.py`
- Unit tests for invoke service parameter normalization
- Unit tests for arq invoke bridge cron and random registration

## Implementation Plan

1. Read `docs/guides/invoke/README.md`, `docs/guides/invoke/api.md`, and
   `docs/guides/testing/README.md`.
2. Add a shared helper for scheduled parameter normalization or a clearly scoped
   arq bridge helper.
3. Replace duplicate cron and random registration normalization with the helper.
4. Audit `create_invoke_random_task()` and decide whether to remove or document
   the `parameters` alias.
5. Keep API request and scheduled metadata contracts unchanged.
6. Update focused unit tests for cron, random, invalid parameter, and alias
   behavior.

## Test Plan

- `uv run pytest tests/unit_tests/invoke/test_invoke_service.py tests/unit_tests/arq/test_invoke_bridge.py -v`
- `uv run pytest tests/integration_tests/invoke/test_arq_cron_bridge.py tests/integration_tests/invoke/test_invoke_routes.py -v`
- `uv run ruff check src/fast_domain/invoke src/fast_domain/arq tests/unit_tests/invoke tests/unit_tests/arq tests/integration_tests/invoke`
- `uv run issuekit check-encoding`
- `issuekit validate`

## Related Resources

- Issue #191: Harden API task execution parameter contract
- Issue #192: Add parameters to arq cron invoke tasks
- Issue #193: Add parameters to arq random invoke tasks
- `src/fast_domain/invoke/execution_parameters.py`
- `src/fast_domain/arq/invoke_bridge.py`

## Handoff

- Summary: Implemented by codex via issuekit implement.

**Completed**: 2026-06-28

## Completion Notes

- Approved scheduled invoke parameter helper refactor.
- Verification: `uv run pytest tests/unit_tests/invoke/test_invoke_service.py tests/unit_tests/arq/test_invoke_bridge.py -v; uv run pytest tests/integration_tests/invoke/test_arq_cron_bridge.py tests/integration_tests/invoke/test_invoke_routes.py -v; uv run ruff check src/fast_domain/invoke src/fast_domain/arq tests/unit_tests/invoke tests/unit_tests/arq tests/integration_tests/invoke; uv run issuekit check-encoding; issuekit validate`
