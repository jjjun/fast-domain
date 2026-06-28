---
id: 191
status: completed
priority: medium
created: 2026-06-28
completed: 2026-06-28
stage: done
title: Harden API task execution parameter contract
---

# Issue #191: Harden API task execution parameter contract

## Problem

`POST /tasks/{task_name}/run` already accepts `TaskExecutionRequest.parameters`
and passes those values to invoke task execution in both sync and async modes.
However, the execution contract is still implicit:

- parameter payload normalization is not centralized
- unknown parameter names are currently left to the Python task call path
- failures from invalid parameter payloads can be reported as generic execution
  failures instead of a clear client error
- the same validation rules cannot be reused by scheduled task execution yet

This makes the public API harder for clients to rely on and leaves no clean
foundation for cron or random scheduled task parameters.

## Proposed Solution

Introduce a small shared helper for invoke task execution parameters.

The first version should keep the scope conservative:

- require the request body `parameters` value to be a JSON object when present
- validate keys against the task's public invoke argument names
- preserve values without type coercion
- reject unknown parameter names with a typed service error
- map that service error to a 422 response from the task run API
- keep existing sync and async success behavior unchanged

This helper should be usable by scheduled execution in later issues.

## Impact

- `src/fast_domain/invoke/service.py`
- `src/fast_domain/invoke/api/routes.py`
- `src/fast_domain/invoke/parameter_metadata.py` or a new focused execution
  parameter module
- `src/fast_domain/invoke/schemas.py`
- invoke route and service tests
- invoke guide/API docs

## Implementation Plan

1. Add a focused helper such as `normalize_task_execution_parameters(task_obj,
   raw_parameters)` in a module owned by invoke execution.
2. Add a typed exception for invalid task execution parameters.
3. Validate that the payload is a mapping and that all keys are known public
   task parameter names.
4. Use the helper before sync execution and before async enqueue.
5. Return HTTP 422 for invalid task execution parameter payloads.
6. Update OpenAPI descriptions and invoke API docs to state that `parameters`
   is a JSON object keyed by `GET /tasks` parameter `api_name` values.
7. Keep value type coercion out of scope for this issue.

## Test Plan

- Add service/unit tests for known parameters, unknown parameters, empty
  parameters, and omitted parameters.
- Add integration tests for `POST /tasks/{task_name}/run` returning 422 for an
  unknown parameter.
- Add tests covering both `mode=sync` and `mode=async` parameter forwarding.
- Run:
  - `uv run pytest tests/unit_tests/invoke/test_invoke_service.py tests/unit_tests/invoke/test_metadata.py -q`
  - `uv run pytest tests/integration_tests/invoke/test_invoke_routes.py -q`
  - `uv run ruff check src/fast_domain/invoke tests/unit_tests/invoke tests/integration_tests/invoke/test_invoke_routes.py`
  - `uv run issuekit check-encoding`
  - `issuekit validate`

## Related Resources

- `src/fast_domain/invoke/api/routes.py`
- `src/fast_domain/invoke/service.py`
- `src/fast_domain/arq/invoke_bridge.py`
- `docs/issues/completed/183_expose_invoke_task_parameter_metadata_in_tasks_api.md`

## Handoff

- Summary: Implemented by codex via issuekit implement.

**Completed**: 2026-06-28

## Completion Notes

- Approved API task execution parameter contract hardening.
- Verification: `Ran unit tests for invoke service/metadata, integration tests for invoke routes, ruff check for invoke sources/tests, issuekit check-encoding, and issuekit validate during approval.`
