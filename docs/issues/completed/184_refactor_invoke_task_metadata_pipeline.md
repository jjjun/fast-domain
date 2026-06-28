---
id: 184
status: completed
priority: medium
created: 2026-06-28
completed: 2026-06-28
stage: done
title: Refactor invoke task metadata pipeline
---

# Issue #184: Refactor invoke task metadata pipeline

## Problem

The invoke task registry now owns too many responsibilities:

- task metadata dataclasses
- task parameter metadata extraction
- task documentation normalization
- registry snapshot construction
- process-local registry storage
- FastAPI lifespan helper

This is visible in `src/fast_domain/invoke/registry.py`, where the file now
contains both registry state management and the parameter metadata logic added
by issue #183. The implementation works, but future additions such as
`choices`, `format`, `sensitive`, or richer UI hints will make this file harder
to maintain.

There is also repeated `TaskMetadata(...)` construction for API metadata and
cron metadata. When new fields are added, the two construction paths can drift.
Issue #183 already made this visible: API metadata includes `parameters`, while
cron metadata intentionally does not. That distinction should be explicit rather
than an incidental difference between two constructor calls.

## Proposed Solution

Split the metadata extraction and metadata construction responsibilities out of
`registry.py` while preserving the public behavior.

Suggested structure:

- `src/fast_domain/invoke/metadata.py`
  - `TaskMetadata`
  - `TaskParameterMetadata`
  - `build_task_metadata(...)`
- `src/fast_domain/invoke/parameter_metadata.py`
  - parameter extraction helper
  - JSON-safe default helper
  - display kind helper
- `src/fast_domain/invoke/registry.py`
  - `TaskRegistrySnapshot`
  - process-local snapshot storage
  - snapshot build/walk orchestration
  - lifespan helper

The exact file names may vary, but the final ownership should be clear:
metadata extraction should not be mixed with global registry state management.

Add a single helper for building `TaskMetadata` from an invoke `Task`:

```python
build_task_metadata(
    name,
    task_obj,
    api_enabled=api_enabled,
    arq_cron=arq_cron,
    arq_random=arq_random,
    include_parameters=True,
)
```

Use that helper for both API metadata and cron metadata, with
`include_parameters=False` for cron metadata unless a future issue needs it.

## Impact

- `src/fast_domain/invoke/registry.py`
- New metadata/extraction modules under `src/fast_domain/invoke/`
- Imports in:
  - `src/fast_domain/invoke/service.py`
  - tests that import `TaskMetadata` or `TaskParameterMetadata`
- Unit tests for registry and metadata extraction

Affected behavior should be unchanged:

- `GET /tasks` response shape remains unchanged.
- `tasks.refresh-registry` behavior remains unchanged.
- `tasks.list-cron` behavior remains unchanged.
- `POST /tasks/{task_name}/run` behavior remains unchanged.

## Implementation Plan

1. Move `TaskMetadata` and `TaskParameterMetadata` to a focused metadata module.
2. Move `_extract_task_parameter_metadata()`, `_json_safe_default()`, and
   `_display_kind()` to a focused parameter metadata module.
3. Add a `build_task_metadata()` helper that centralizes doc normalization,
   tracking flag extraction, schedule metadata, and optional parameter
   extraction.
4. Update `registry._collect_snapshot_from_collection()` to call the helper for
   API metadata and cron metadata.
5. Preserve current imports through direct imports from the new modules. Add
   temporary re-exports from `registry.py` only if needed for compatibility with
   existing tests or downstream imports.
6. Update tests to import metadata classes from the intended module.
7. Keep compatibility aliases documented if re-exports are retained.
8. Run focused invoke tests and issuekit validation.

## Acceptance Criteria

- `registry.py` no longer contains parameter extraction internals.
- `TaskMetadata` construction is centralized in one helper.
- API metadata includes `parameters` exactly as before.
- Cron metadata remains schedule-oriented and does not accidentally include
  parameter metadata unless explicitly requested.
- Existing `GET /tasks` integration tests pass unchanged or with import-only
  adjustments.
- Existing cron task listing tests pass.
- No task execution behavior changes.

## Test Plan

- `uv run pytest tests/unit_tests/invoke/test_registry.py tests/unit_tests/invoke/test_invoke_service.py tests/unit_tests/invoke/test_invoke_tasks.py tests/integration_tests/invoke/test_invoke_routes.py -q`
- `uv run ruff check src/fast_domain/invoke tests/unit_tests/invoke tests/integration_tests/invoke/test_invoke_routes.py`
- `uv run issuekit check-encoding`
- `issuekit validate`

## Related Resources

- Issue #183: Expose invoke task parameter metadata in tasks API
- `src/fast_domain/invoke/registry.py`
- `src/fast_domain/invoke/service.py`
- `docs/guides/invoke/api.md`

## Handoff

- Summary: Implemented by codex via issuekit implement.

**Completed**: 2026-06-28

## Completion Notes

- Approved metadata pipeline refactor.
- Verification: `Ran pytest for invoke registry, metadata, service, tasks, and routes; ran ruff check for invoke sources and tests.`
