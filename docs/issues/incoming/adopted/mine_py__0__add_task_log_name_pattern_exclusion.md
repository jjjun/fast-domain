---
origin: mine-py#0@e5c84801
to: fast-domain
reply_to: 
created: 2026-06-07
title: Add task log name pattern exclusion
---

# Proposal: Add task log name pattern exclusion

## Problem

mine-js-monorepo proposed a dashboard Tasks view improvement that needs reusable client-side filter groups to hide noisy scheduled task families such as `zoo-media.*` and `voicescript.process-*`.

The runnable task list can be filtered on the client, but `/tasks/logs` is paginated by the API. If the dashboard filters task logs after pagination, page sizes, total counts, and infinite scroll behavior become misleading. The API already supports exact-name exclusion through `exclude_task_names`; the missing piece is server-side pattern exclusion.

This belongs in fast-domain because `/tasks/logs`, `TaskLogFilterParams`, and `TaskLogRepository` are implemented under `fast_domain.invoke`, not in mine-py.

## Requested API Change

Add pattern-based task-name exclusion to `GET /tasks/logs`.

Suggested query parameter:

- `exclude_task_name_patterns?: list[str] | None`

Suggested matching semantics:

- Treat `*` as a wildcard for zero or more characters.
- Match against the full task name, not an arbitrary substring, so `zoo-media.*` matches `zoo-media.collect` but not `prefix-zoo-media.collect`.
- Keep `exclude_task_names` for exact-name exclusions and apply both filters when both are provided.
- Apply exclusions before pagination and total-count calculation.

## Compatibility

This should be additive and should not change existing callers. Existing `task_name`, `status`, `error_only`, `exclude_task_names`, `offset`, `limit`, and `include_count` behavior should remain unchanged.

## Verification Suggestions

- Add repository tests proving `exclude_task_name_patterns=zoo-media.*` excludes matching task logs before pagination.
- Add a combined exact-name plus pattern exclusion test.
- Verify OpenAPI exposes the new query parameter as a repeated string array.

## Origin

Forwarded from mine-py incoming proposal `mine_js_monorepo__0__add_task_log_name_pattern_exclusion.md` created 2026-06-07 from `mine-js-monorepo#0@22f057a7`.
