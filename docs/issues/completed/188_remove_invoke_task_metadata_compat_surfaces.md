---
id: 188
status: completed
priority: medium
created: 2026-06-28
completed: 2026-06-28
stage: done
title: Remove invoke task metadata compatibility surfaces
---

# Issue #188: Remove invoke task metadata compatibility surfaces

## Problem

The invoke task metadata refactor kept several compatibility surfaces so the
change could land safely:

- `fast_domain.invoke.registry.TaskMetadata`
- `fast_domain.invoke.registry.TaskParameterMetadata`
- `fast_domain.invoke.service.get_api_enabled_tasks()`
- `fast_domain.invoke.service.CronTaskMetadata`

mine-py is currently the only known consumer and it does not use these typed
compatibility surfaces. It consumes the public `GET /tasks` payload and calls
registry refresh helpers directly. Keeping the compatibility names now adds
extra imports, duplicate test paths, and ambiguity about which module owns task
metadata types.

## Proposed Solution

Remove the compatibility-only typed surfaces and make the ownership explicit:

1. Stop re-exporting metadata types from `fast_domain.invoke.registry`.
   - New code should import `TaskMetadata` and `TaskParameterMetadata` from
     `fast_domain.invoke.metadata`.
   - Keep registry focused on registry state, snapshot construction, and
     lifecycle helpers.
2. Remove `get_api_enabled_tasks()` from `fast_domain.invoke.service`.
   - The API route already uses `get_api_enabled_task_payloads()`.
   - Tests should cover the payload helper and public API route, not the old
     typed-list helper.
3. Remove `CronTaskMetadata = TaskMetadata`.
   - Use `TaskMetadata` directly in `get_cron_configured_tasks()` annotations
     and tests.
4. Update unit and integration tests to import metadata types from
   `fast_domain.invoke.metadata`.
5. Keep the public HTTP response shape unchanged.

## Impact

- `src/fast_domain/invoke/registry.py`
- `src/fast_domain/invoke/service.py`
- `tests/unit_tests/invoke/test_invoke_service.py`
- `tests/unit_tests/invoke/test_invoke_tasks.py`
- Any docs that still point new code at registry metadata exports

## Constraints

- Do not change `GET /tasks` response JSON.
- Do not change cron task listing output.
- Do not remove `TaskMetadata` or `TaskParameterMetadata` themselves in this
  issue; only remove the old import locations and compatibility helper.
- If any fast-domain or mine-py production usage is found during
  implementation, stop and update the issue with the exact references before
  removing the surface.

## Acceptance Criteria

- `from fast_domain.invoke.registry import TaskMetadata` is no longer a
  supported import path in fast-domain.
- `get_api_enabled_tasks()` is removed.
- `CronTaskMetadata` is removed.
- `get_api_enabled_task_payloads()` remains the service helper used by
  `GET /tasks`.
- `get_cron_configured_tasks()` still returns task metadata objects suitable for
  `list_cron`.
- Tests no longer cover the removed compatibility helper or aliases.

## Test Plan

- `uv run pytest tests/unit_tests/invoke/test_invoke_service.py tests/unit_tests/invoke/test_invoke_tasks.py tests/unit_tests/invoke/test_registry.py tests/unit_tests/invoke/test_metadata.py -q`
- `uv run pytest tests/integration_tests/invoke/test_invoke_routes.py tests/integration_tests/invoke/test_invoke_auth_routes.py -q`
- `uv run ruff check src/fast_domain/invoke tests/unit_tests/invoke tests/integration_tests/invoke/test_invoke_routes.py tests/integration_tests/invoke/test_invoke_auth_routes.py`
- `uv run issuekit check-encoding`
- `issuekit validate`

## Related Resources

- Issue #184: Refactor invoke task metadata pipeline
- Issue #185: Optimize tasks list metadata response
- mine-py issue #353: Verify mine-py task metadata contract after fast-domain
  invoke refactor

## Handoff

- Summary: Implemented by codex via issuekit implement.

**Completed**: 2026-06-28

## Completion Notes

- Approved removal of invoke metadata compatibility surfaces.
- Verification: `Ran invoke service/tasks/registry/metadata unit tests, invoke route/auth integration tests, ruff check for invoke sources/tests, issuekit check-encoding, and issuekit validate.`
