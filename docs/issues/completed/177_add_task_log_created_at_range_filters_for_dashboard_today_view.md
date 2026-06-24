---
id: 177
status: completed
priority: medium
created: 2026-06-24
completed: 2026-06-24
stage: done
origin: mine-js-monorepo#0@8765665e
title: Add task log created-at range filters for dashboard today view
---

# Issue #177: Add task log created-at range filters for dashboard today view

## Problem

The `GET /tasks/logs` endpoint supports pagination, sorting, task name,
status, `error_only`, exact task-name exclusions, and wildcard task-name
exclusions, but it does not expose a way to filter by `TaskLog.created_at`.

The mine-dashboard Tasks screen needs a "today" view. Filtering on the client
after a paginated API response can make a page look empty while later pages
still contain matching logs, and it makes `total` / `hasMore` inconsistent with
the visible result set.

## Proposed Solution

Add two optional query parameters to `GET /tasks/logs` through
`TaskLogFilterParams`:

- `created_at_from`: include logs with `created_at >= created_at_from`
- `created_at_to`: include logs with `created_at < created_at_to`

Keep this as a small endpoint-specific filter extension. Do not introduce a new
generic range-filter framework unless the existing repom/filter API already has
one that fits without broad changes.

The range must be applied in `TaskLogRepository._build_filters()` before list
pagination and before total-count calculation, just like existing task-name
filters and exclusions. The range must combine with existing filters such as
`task_name`, `status`, `error_only`, `exclude_task_names`, and
`exclude_task_name_patterns`.

Expose both query parameters in OpenAPI as date-time values so downstream
clients can regenerate typed APIs.

## Impact

- `src/fast_domain/invoke/repository.py`
- `src/fast_domain/invoke/api/routes.py`
- `tests/unit_tests/invoke/test_invoke_repository.py`
- `tests/integration_tests/invoke/test_invoke_routes.py`
- Downstream clients can request a half-open "today" range computed in their
  local timezone.

## Implementation Plan

1. Add `created_at_from` and `created_at_to` optional `datetime` fields to
   `TaskLogFilterParams`.
2. Extend `TaskLogRepository._build_filters()` with `created_at >= from` and
   `created_at < to` filters.
3. Add repository tests for lower bound, upper bound, half-open range behavior,
   and combining the range with an existing filter.
4. Add route integration tests proving the range is applied before pagination
   and count.
5. Add an OpenAPI test asserting both query parameters are exposed.

## Test Plan

- `uv run pytest tests/unit_tests/invoke/test_invoke_repository.py -v`
- `uv run pytest tests/integration_tests/invoke/test_invoke_routes.py -v`
- `issuekit validate`

## Related Resources

- Origin: `mine-js-monorepo#0@8765665e`
- Incoming proposal:
  `docs/issues/incoming/adopted/mine_js_monorepo__0__add_task_log_created_at_range_filters_for_dashboard_today_view.md`

## Handoff

- Summary: Implemented by codex via issuekit implement.

**Completed**: 2026-06-24

## Completion Notes

- Added created_at range filters for task log listing.
- Verification: `uv run pytest tests/unit_tests/invoke/test_invoke_repository.py -v; uv run pytest tests/integration_tests/invoke/test_invoke_routes.py -v; uv run issuekit check-encoding; issuekit validate`
