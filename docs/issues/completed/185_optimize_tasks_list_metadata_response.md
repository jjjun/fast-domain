---
id: 185
status: completed
priority: medium
created: 2026-06-28
completed: 2026-06-28
stage: done
title: Optimize tasks list metadata response
---

# Issue #185: Optimize tasks list metadata response

## Problem

`GET /tasks` serves cached registry metadata, but the service layer still
rebuilds `TaskMetadata` objects on each request:

```python
tasks_metadata = [
    TaskMetadata(
        name=metadata.name,
        doc=metadata.doc,
        track=metadata.track,
        api_enabled=metadata.api_enabled,
        is_running=metadata.name in running_names,
        arq_cron=metadata.arq_cron,
        arq_random=metadata.arq_random,
        parameters=metadata.parameters,
    )
    for metadata in snapshot.api_metadata
]
```

For small projects this is cheap. For downstream projects with many invoke
tasks, repeated metadata object rebuilding and repeated `to_dict()` conversion
add avoidable overhead, especially when dashboards poll the task list.

The expensive running-state path is already optional through
`include_running=false`, but that fast path still rebuilds metadata objects.

## Proposed Solution

Store a precomputed API response payload in the task registry snapshot for the
`include_running=false` case.

Suggested design:

- Add `api_metadata_payload: list[dict]` or an equivalent cached serialized
  representation to `TaskRegistrySnapshot`.
- Build that payload once during snapshot construction.
- When `get_api_enabled_tasks(include_running=False)` is called, return the
  cached payload or expose a new helper that returns payload dictionaries
  directly.
- When `include_running=True`, overlay only the `is_running` values onto the
  cached payload instead of reconstructing every `TaskMetadata` field manually.

Keep the API route simple:

```python
return get_api_enabled_task_payloads(include_running=include_running)
```

The exact helper name can vary, but request-time work should be limited to
running-state overlay when running state is requested.

## Impact

- `src/fast_domain/invoke/registry.py`
- `src/fast_domain/invoke/service.py`
- `src/fast_domain/invoke/api/routes.py`
- Tests for task list response and service behavior

Affected behavior:

- `GET /tasks` response JSON remains unchanged.
- `include_running=false` becomes a cheaper pure snapshot read.
- `include_running=true` still performs running-state lookup and overlays the
  result.

## Constraints

- Do not remove the existing `get_api_enabled_tasks()` behavior unless all
  internal callers and tests are updated safely.
- Avoid returning mutable internal snapshot dictionaries directly if callers
  might mutate them. Return shallow copies where needed.
- Preserve `TaskMetadata` for code paths that need typed metadata rather than
  response payloads.
- Do not add execution-time validation or task execution changes.

## Implementation Plan

1. Identify all internal callers of `get_api_enabled_tasks()`.
2. Add a cached serialized payload to `TaskRegistrySnapshot`, or add a service
   level helper that caches serialized metadata alongside the snapshot.
3. Add `get_api_enabled_task_payloads(include_running=True)` or equivalent.
4. Update `GET /tasks` to use the payload helper.
5. Keep `get_api_enabled_tasks()` for typed metadata compatibility, but avoid
   using it on the route hot path if it rebuilds objects.
6. For `include_running=true`, fetch running task names once and overlay
   `is_running` onto shallow copies of cached payload items.
7. Add tests proving `include_running=false` does not call
   `TaskLogManager.get_running_task_names()`.
8. Add tests proving response JSON is unchanged.

## Acceptance Criteria

- `GET /tasks?include_running=false` does not rebuild `TaskMetadata` objects per
  request on the route path.
- `GET /tasks?include_running=false` does not call running-state lookup.
- `GET /tasks` still returns correct `is_running` values when
  `include_running=true`.
- Response fields from issues #179 and #183 remain present.
- Existing task list integration tests pass.

## Test Plan

- `uv run pytest tests/unit_tests/invoke/test_invoke_service.py tests/integration_tests/invoke/test_invoke_routes.py -q`
- Add a focused test that patches `TaskLogManager.get_running_task_names` and
  asserts it is not called for `include_running=false`.
- Add a focused test that mutating one response payload does not mutate the
  cached snapshot payload.
- `uv run ruff check src/fast_domain/invoke tests/unit_tests/invoke tests/integration_tests/invoke/test_invoke_routes.py`
- `uv run issuekit check-encoding`
- `issuekit validate`

## Related Resources

- Issue #061: dashboard concurrent API latency and phase instrumentation
- Issue #183: Expose invoke task parameter metadata in tasks API
- `src/fast_domain/invoke/service.py`
- `src/fast_domain/invoke/api/routes.py`

## Handoff

- Summary: Implemented by codex via issuekit implement.

**Completed**: 2026-06-28

## Completion Notes

- Approved cached task metadata payload implementation.
- Verification: `Ran pytest for invoke registry, metadata, service, task, route, and auth route tests; ran ruff check for invoke sources and related tests.`
