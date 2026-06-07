---
id: 171
status: completed
priority: medium
created: 2026-06-07
completed: 2026-06-07
stage: done
origin: mine-py#0@e5c84801
title: Add task log name pattern exclusion
---

# Issue #171: Add task log name pattern exclusion

## Problem

`GET /tasks/logs` already supports exact task-name exclusion through
`exclude_task_names`, but dashboards also need to hide noisy task families such
as scheduled media or transcript workers. Filtering those families after the API
response is not correct because `/tasks/logs` is paginated and counted by the
server.

fast-domain owns this behavior because the task log endpoint, filter params, and
repository live under `fast_domain.invoke`.

## Proposed Solution

Add an additive `exclude_task_name_patterns` query parameter to
`TaskLogFilterParams` and apply it in `TaskLogRepository` before pagination and
counting.

Matching rules:

- Accept repeated string query values, like `exclude_task_names`.
- Treat `*` as a wildcard for zero or more characters.
- Match the whole task name. Do not wrap patterns in implicit substring
  wildcards.
- Keep `exclude_task_names` as exact-name exclusion.
- Apply exact-name and pattern exclusions together when both are present.
- Do not add dashboard-specific default patterns or config.

## Impact

- `src/fast_domain/invoke/repository.py`
- `src/fast_domain/invoke/api/routes.py` OpenAPI exposure through
  `TaskLogFilterParams`
- `docs/guides/invoke/api.md` if the API guide is updated with the new query
  option
- Task log list behavior for callers that opt in to the new query parameter

## Implementation Plan

1. Add `exclude_task_name_patterns: list[str] | None` to `TaskLogFilterParams`
   with an empty-list default and a clear field description.
2. Add a small repository helper that converts the supported wildcard syntax to
   an escaped SQL `LIKE` pattern: escape SQL wildcard characters first, then
   translate `*` to `%`.
3. In `_build_filters`, add `NOT LIKE ... ESCAPE` filters for each pattern and
   keep the existing `exclude_task_names` exact exclusion unchanged.
4. Ensure filters are built before the repository performs pagination and
   `include_count` total calculation.
5. Document the new query parameter in the invoke API guide if implementation
   changes API docs in this issue.

## Test Plan

- Add repository coverage for pattern exclusion, including `zoo-media.*`
  excluding `zoo-media.collect` while keeping `prefix-zoo-media.collect`.
- Add repository or route coverage for combined exact-name and pattern
  exclusion.
- Add route coverage that verifies pagination and `total` are computed after
  the exclusion filters.
- Verify OpenAPI exposes `exclude_task_name_patterns` as a repeated string
  query parameter.
- Run `uv run pytest tests/unit_tests/invoke/test_invoke_repository.py -v`.
- Run `uv run pytest tests/integration_tests/invoke/test_invoke_routes.py -v`.
- Run `uv run issuekit check-encoding`.
- Run `issuekit validate`.

## Related Resources

- Adopted proposal: `docs/issues/incoming/adopted/mine_py__0__add_task_log_name_pattern_exclusion.md`
- Origin: `mine-py#0@e5c84801`
- Forwarded origin: `mine-js-monorepo#0@22f057a7`

## Handoff

- Summary: Added exclude_task_name_patterns query support for task logs using escaped whole-name LIKE patterns, with repository and route coverage for combined exclusions, pagination/count behavior, and OpenAPI exposure.
- Branch: `main`
- Commit: `c3017d6`

**Completed**: 2026-06-07

## Completion Notes

- Approved by codex.
- Verification: `Reviewed commit c3017d6. Verified pattern and combined exclusions, pagination/count behavior, OpenAPI exposure, issue validation, and encoding with: uv run pytest tests/unit_tests/invoke/test_invoke_repository.py -v; uv run pytest tests/integration_tests/invoke/test_invoke_routes.py -v; issuekit validate; uv run issuekit check-encoding.`
