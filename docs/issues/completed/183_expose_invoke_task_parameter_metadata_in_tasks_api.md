---
id: 183
status: completed
priority: medium
created: 2026-06-28
completed: 2026-06-28
stage: done
title: Expose invoke task parameter metadata in tasks API
---

# Issue #183: Expose invoke task parameter metadata in tasks API

## Problem

`GET /tasks` returns API-enabled invoke task metadata, but it does not expose the
task parameters that can be passed through `POST /tasks/{task_name}/run`.
Frontend clients can see the task name, description, tracking flag, running
state, and schedule metadata, but they cannot display which parameters are
available or which JSON keys should be sent in the run request.

The existing execution path already accepts a JSON object:

```json
{
  "parameters": {
    "destination": "/backups"
  }
}
```

The missing piece is a read-only metadata contract for the available task
parameters. This issue intentionally does not change task execution, input
validation, or enqueue behavior.

## Proposed Solution

Add a minimal `parameters` field to each `TaskMetadata` item returned by
`GET /tasks`.

The first version should be display-oriented and read-only. It should describe
the current invoke task signature without making it a strict validation schema.
Use the API execution key as the primary name, and keep CLI flag names separate:

```json
{
  "name": "create-admin",
  "parameters": [
    {
      "api_name": "display_name",
      "cli_names": ["display-name", "d"],
      "kind": "str",
      "required": false,
      "default": null,
      "help": "Optional display name",
      "positional": false,
      "value_optional": false,
      "iterable": false,
      "incrementable": false
    }
  ]
}
```

Keep the initial contract conservative:

- `api_name`: the key clients must use inside `TaskExecutionRequest.parameters`.
- `cli_names`: CLI names such as `display-name` and generated short flags.
- `kind`: a coarse display type derived from invoke argument metadata.
- `required`: true only when the underlying function parameter has no default.
- `default`: JSON-safe default when representable, otherwise null.
- `help`: per-parameter help text when available.
- `positional`: whether invoke treats the parameter as positional for CLI.
- `value_optional`: whether invoke treats the flag value as optional.
- `iterable`: whether invoke treats the value as list-like.
- `incrementable`: whether invoke treats the flag as incrementable.

Return `parameters: []` for tasks with no public parameters so the response
shape is stable for frontend clients.

## Design Notes

Build the parameter metadata during task registry snapshot creation, not per
request. `GET /tasks` already serves cached metadata from the registry, and this
feature should preserve that behavior.

Do not call `Task.get_arguments()` without guarding its side effects. Invoke
uses `self.help.pop(...)` while building argument objects, so a naive call during
registry build can mutate `task.help` and break later help/doc handling. If using
`Task.get_arguments()`, copy and restore the task help value in a `try/finally`
block. Alternatively, derive metadata from `inspect.signature(task.body)`, but
that must still preserve invoke naming behavior such as `display_name` becoming
`display-name` for CLI flags.

Keep API names and CLI names distinct. API execution currently calls
`task.body(context, **kwargs)`, so the JSON key is the Python parameter name
such as `display_name`, not the CLI flag name `display-name`.

Do not add execution-time validation in this issue. Unknown-parameter rejection,
required-parameter enforcement, richer type conversion, `choices`, `format`, and
UI-specific hints should be follow-up work after the display contract is stable.

## Impact

- `src/fast_domain/invoke/registry.py`
- `src/fast_domain/invoke/service.py`
- `src/fast_domain/invoke/schemas.py`
- `src/fast_domain/invoke/api/routes.py` only if needed for typing or examples
- `docs/guides/invoke/api.md`
- `docs/guides/invoke/README.md`
- Unit tests for registry metadata extraction and service propagation
- Integration tests for `GET /tasks` response and OpenAPI schema

Affected behavior:

- `GET /tasks` returns `parameters` for each API-enabled task.
- `POST /tasks/{task_name}/run` behavior is unchanged.
- Task registry build remains the only expensive metadata extraction point.

Security:

- `/tasks` remains admin-only.
- Do not expose parameter values from prior executions.
- Do not mark parameters as sensitive in this first pass unless such metadata is
  explicitly added later.

## Implementation Plan

1. Add a frozen `TaskParameterMetadata` dataclass in
   `src/fast_domain/invoke/registry.py`.
2. Add `parameters: list[TaskParameterMetadata]` to `TaskMetadata`, defaulting
   to an empty list.
3. Implement a small extraction helper that reads an invoke `Task` and returns
   `TaskParameterMetadata` values for all task body parameters except the
   leading invoke context.
4. Preserve Invoke semantics for positional, value-optional, iterable,
   incrementable, dashed CLI names, and generated short flags.
5. Guard against `Task.get_arguments()` mutating `task.help`, or avoid
   `Task.get_arguments()` if the implementation can preserve equivalent naming
   behavior cleanly.
6. Ensure defaults are JSON-safe. For unsupported defaults, return `null` and do
   not raise during registry build.
7. Populate parameter metadata for API-enabled tasks in
   `_collect_snapshot_from_collection()`.
8. Propagate `parameters` through `get_api_enabled_tasks()`.
9. Add Pydantic response schemas for task parameter metadata and include
   `parameters: list[...] = Field(default_factory=list)` on
   `TaskMetadataResponse`.
10. Update the OpenAPI example for `TaskMetadataResponse`.
11. Update invoke API docs to define the parameter metadata contract and clarify
    that `api_name` is the JSON key for task execution while `cli_names` are
    display-only CLI names.
12. Add a short frontend/client usage note that task list UIs may display
    `parameters`, but should not treat `kind` as a complete validation schema.

## Acceptance Criteria

- `GET /tasks` includes `parameters` for every returned task.
- Tasks without user parameters return `parameters: []`.
- A task with `display_name=None` reports `api_name: "display_name"` and a CLI
  name of `display-name`.
- A task with per-parameter help exposes that help on the matching parameter.
- Registry metadata extraction does not mutate `task.help`.
- Schedule fields from issue 179 (`arq_cron` and `arq_random`) continue to pass
  through unchanged.
- `POST /tasks/{task_name}/run` behavior is unchanged.
- The OpenAPI schema exposes the parameter metadata response shape.
- Docs describe the public contract and explicitly state that execution
  validation is out of scope for this issue.

## Test Plan

- Add unit tests in `tests/unit_tests/invoke/test_registry.py` for:
  - required parameter extraction
  - defaulted parameter extraction
  - underscore API name versus dashed CLI name
  - boolean, int, string, and iterable display kinds
  - parameter help extraction
  - no mutation of `task.help`
- Add or update unit tests in `tests/unit_tests/invoke/test_invoke_service.py`
  for `get_api_enabled_tasks()` propagation.
- Add integration tests in
  `tests/integration_tests/invoke/test_invoke_routes.py` for:
  - `GET /tasks` response includes `parameters`
  - task with no parameters returns an empty list
  - OpenAPI exposes the new schema fields
- Run:
  `uv run pytest tests/unit_tests/invoke/test_registry.py tests/unit_tests/invoke/test_invoke_service.py tests/integration_tests/invoke/test_invoke_routes.py -q`
- Run:
  `uv run issuekit check-encoding`
- Run:
  `issuekit validate`

## Related Resources

- `docs/guides/invoke/README.md`
- `docs/guides/invoke/api.md`
- `docs/guides/invoke/loader.md`
- `docs/guides/testing/README.md`
- `src/fast_domain/invoke/registry.py`
- `src/fast_domain/invoke/schemas.py`
- `src/fast_domain/invoke/service.py`
- `src/fast_domain/invoke/api/routes.py`
- Issue #179: Expose invoke task cron schedule in tasks list API

## Handoff

- Summary: Implemented by codex via issuekit implement.

**Completed**: 2026-06-28

## Completion Notes

- Approved parameter metadata API implementation.
- Verification: `uv run pytest tests/unit_tests/invoke/test_registry.py tests/unit_tests/invoke/test_invoke_service.py tests/integration_tests/invoke/test_invoke_routes.py -q; uv run ruff check changed invoke files; uv run issuekit check-encoding; issuekit validate`
