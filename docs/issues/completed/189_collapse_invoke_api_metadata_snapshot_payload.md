---
id: 189
status: completed
priority: medium
created: 2026-06-28
completed: 2026-06-28
stage: done
title: Collapse invoke API metadata snapshot payload
---

# Issue #189: Collapse invoke API metadata snapshot payload

## Problem

`TaskRegistrySnapshot` currently stores API task metadata in two forms:

- `api_metadata: list[TaskMetadata]`
- `api_metadata_payload: list[dict[str, Any]]`

The payload is what the `GET /tasks` route needs. The typed `api_metadata`
list remains mostly for compatibility and tests. Once issue #188 removes the
typed service compatibility path, keeping both forms becomes unnecessary
duplication:

- snapshot construction serializes metadata twice in some paths
- request-time payload code has to choose between two concepts
- tests can accidentally assert implementation details instead of the public
  payload contract

mine-py currently has one test assertion that `snapshot.api_metadata` is
non-empty. That test can move to `snapshot.api_metadata_payload` when mine-py
updates after this issue.

## Proposed Solution

Make the API payload the single stored representation for API-enabled tasks in
the registry snapshot.

Suggested design:

1. Remove `api_metadata` from `TaskRegistrySnapshot`.
2. Keep `api_metadata_payload: list[dict[str, Any]]` as the stored API list.
3. During snapshot construction:
   - build `TaskMetadata` locally only long enough to call `to_dict()`, or add
     a focused payload builder if that reads better after issue #188
   - append the resulting dict to `api_metadata_payload`
4. Update registry logging and `tasks.refresh-registry` to count
   `len(snapshot.api_metadata_payload)`.
5. Update tests to assert payload content directly.
6. Send a cross-project proposal to mine-py if its current submodule update
   still references `snapshot.api_metadata`.

## Impact

- `src/fast_domain/invoke/registry.py`
- `src/fast_domain/invoke/service.py`
- `src/fast_domain/invoke/tasks/tasks.py`
- `tests/unit_tests/invoke/test_registry.py`
- `tests/unit_tests/invoke/test_invoke_service.py`
- mine-py follow-up proposal if needed

## Constraints

- Do this after issue #188, or include its cleanup in the same implementation
  only if the reviewer agrees.
- Do not change `GET /tasks` response JSON.
- Do not change cron metadata storage in this issue unless it is mechanically
  required. `cron_metadata` can remain typed because `list_cron` uses typed
  schedule metadata.
- Preserve defensive copying in `get_api_enabled_task_payloads()` so callers
  cannot mutate cached snapshot payloads.

## Acceptance Criteria

- `TaskRegistrySnapshot` no longer has `api_metadata`.
- The registry stores exactly one API-enabled task list:
  `api_metadata_payload`.
- `GET /tasks?include_running=false` remains a cached snapshot payload read.
- `GET /tasks?include_running=true` still overlays only `is_running`.
- `tasks.refresh-registry` still reports the number of API-enabled tasks.
- Tests assert public payload dictionaries rather than the removed typed API
  metadata list.

## Test Plan

- `uv run pytest tests/unit_tests/invoke/test_registry.py tests/unit_tests/invoke/test_invoke_service.py tests/unit_tests/invoke/test_invoke_tasks.py tests/unit_tests/invoke/test_metadata.py -q`
- `uv run pytest tests/integration_tests/invoke/test_invoke_routes.py tests/integration_tests/invoke/test_invoke_auth_routes.py -q`
- `uv run ruff check src/fast_domain/invoke tests/unit_tests/invoke tests/integration_tests/invoke/test_invoke_routes.py tests/integration_tests/invoke/test_invoke_auth_routes.py`
- `uv run issuekit check-encoding`
- `issuekit validate`

## Related Resources

- Issue #185: Optimize tasks list metadata response
- Issue #188: Remove invoke task metadata compatibility surfaces
- mine-py issue #353: Verify mine-py task metadata contract after fast-domain
  invoke refactor

## Handoff

- Summary: Implemented by codex via issuekit implement.

**Completed**: 2026-06-28

## Completion Notes

- Approved payload-only API metadata snapshot.
- Verification: `Ran invoke registry/service/tasks/metadata unit tests, invoke route/auth integration tests, ruff check for invoke sources/tests, issuekit check-encoding, issuekit validate, and sent mine-py follow-up proposal for snapshot.api_metadata_payload.`
