---
id: 179
status: completed
priority: medium
created: 2026-06-25
completed: 2026-06-25
stage: done
title: Expose invoke task cron schedule in tasks list API
---

# Issue #179: Expose invoke task cron schedule in tasks list API

## Problem

`GET /tasks` returns invoke task metadata to the frontend, but it does not
include the scheduling configuration (`arq_cron` / `arq_random`) of each task.

The data already flows almost all the way to the response. The decorator stores
`task_obj.arq_cron` / `task_obj.arq_random`
(`src/fast_domain/invoke/decorators.py`), `TaskMetadata` carries both fields and
`TaskMetadata.to_dict()` emits them when present
(`src/fast_domain/invoke/registry.py`), and `get_api_enabled_tasks()` propagates
them (`src/fast_domain/invoke/service.py`).

The only gap is the response schema. `GET /tasks` declares
`response_model=List[TaskMetadataResponse]`
(`src/fast_domain/invoke/api/routes.py`), and `TaskMetadataResponse`
(`src/fast_domain/invoke/schemas.py`) does not define `arq_cron` or
`arq_random`. FastAPI validates the outgoing payload against the response model
and drops undeclared keys, so the schedule data produced by `to_dict()` never
reaches the client.

The frontend wants to display each task's schedule (read-only) alongside the
existing task list, so it should arrive in the same `GET /tasks` response.

## Proposed Solution

Plan A (minimal): add the two scheduling fields to `TaskMetadataResponse` so the
already-produced data passes through the response model.

- Add `arq_cron: Optional[Dict[str, Any]] = Field(None, ...)`.
- Add `arq_random: Optional[Dict[str, Any]] = Field(None, ...)`.

Keep this strictly read-only metadata. Do not add any create/update/delete path
for schedules. The schedule is declared in code via the `@task` decorator and is
not editable through the API.

Do not change `get_api_enabled_tasks()`, `TaskMetadata`, or `to_dict()`; they
already carry the fields. The only required code change is the schema. With the
new Optional fields defaulting to `None`, the response will always contain both
keys (null when a task has no schedule), giving the frontend a stable shape.

Update the OpenAPI example in `TaskMetadataResponse.model_config` so the new
fields appear in generated client types. Keep the existing fields and example
values intact.

## Impact

- `src/fast_domain/invoke/schemas.py` (add two fields, extend example)
- `tests/integration_tests/invoke/test_invoke_routes.py` (response + OpenAPI)
- Affected behavior: `GET /tasks` now returns `arq_cron` and `arq_random` for
  each API-enabled task (null when unscheduled). No change to execution, enqueue,
  or task-log endpoints.
- Security: `/tasks` is already admin-only via
  `Depends(get_current_user_with_role("admin"))`; this only widens the
  read-only payload for admins.

## Implementation Plan

1. Add `arq_cron` and `arq_random` as `Optional[Dict[str, Any]]` fields
   defaulting to `None` on `TaskMetadataResponse` in
   `src/fast_domain/invoke/schemas.py`, with descriptions.
2. Extend the `model_config` `json_schema_extra` example to include both fields
   (e.g. `"arq_cron": {"hour": 3, "minute": 0}` and `"arq_random": null`).
3. Confirm no other layer needs changes: `to_dict()` already emits the fields and
   `get_api_enabled_tasks()` already forwards them.
4. Add an integration test in `tests/integration_tests/invoke/test_invoke_routes.py`
   that mocks `get_api_enabled_tasks` to return a `TaskMetadata` with
   `arq_cron={"hour": 3, "minute": 0}` and asserts the `GET /tasks` JSON includes
   `arq_cron` with that value.
5. Add an integration test covering `arq_random` (e.g.
   `arq_random={"runs": 5, "window": "1d"}`) passing through the response.
6. Add an integration test asserting a task without a schedule returns
   `arq_cron` and `arq_random` as `null` (stable key presence).
7. Add an OpenAPI test asserting the `TaskMetadataResponse` schema component
   exposes `arq_cron` and `arq_random` properties (mirror the existing
   `test_openapi_*` patterns).

## Test Plan

- `uv run pytest tests/integration_tests/invoke/test_invoke_routes.py -v`
- `uv run pytest tests/unit_tests/invoke/test_invoke_service.py -v`
- `uv run issuekit check-encoding`
- `issuekit validate`

## Related Resources

- `src/fast_domain/invoke/schemas.py`
- `src/fast_domain/invoke/registry.py`
- `src/fast_domain/invoke/service.py`
- `src/fast_domain/invoke/api/routes.py`
- `docs/guides/invoke/README.md` (Arq schedule section)
- `docs/guides/invoke/api.md`

## Handoff

- Summary: Implemented by codex via issuekit implement.

**Completed**: 2026-06-25

## Completion Notes

- Approved by codex.
- Verification: `Reviewed diff: TaskMetadataResponse now declares arq_cron/arq_random as Optional[Dict[str,Any]] defaulting to None, with extended OpenAPI example. No changes to to_dict()/service/registry as intended (Plan A, read-only passthrough). Tests added for arq_cron, arq_random, null-when-unscheduled, and OpenAPI schema exposure. Ran: uv run pytest tests/integration_tests/invoke/test_invoke_routes.py tests/unit_tests/invoke/test_invoke_service.py -q -> 53 passed; schemas.py coverage 100%.`
