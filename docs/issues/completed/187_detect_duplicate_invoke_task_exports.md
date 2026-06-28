---
id: 187
status: completed
priority: low
created: 2026-06-28
completed: 2026-06-28
stage: done
title: Detect duplicate invoke task exports
---

# Issue #187: Detect duplicate invoke task exports

## Problem

The loader and registry collect tasks by module namespace and task name. This
allows intentional aliases, but it also means the same invoke `Task` object can
appear under multiple names if a project re-exports task objects from multiple
modules.

The repository already has one explicit guard for this pattern:
`src/fast_domain/invoke/tasks/ops.py` sets
`__fast_domain_skip_task_collection__ = True` so root-level operator tasks are
not collected twice.

Downstream projects may not know they need the same guard. If they re-export
task objects, `/tasks` can show duplicate rows that refer to the same task body
or the Arq worker can register redundant task wrappers under different names.

Automatically deleting duplicates would be risky because aliases can be
intentional. The first step should be detection and observability.

## Proposed Solution

Add duplicate export detection during registry snapshot construction or loader
collection.

Suggested behavior:

- Detect when the same `Task` object identity is collected under more than one
  full task name.
- Log a warning that includes the duplicate names and the module/task context
  when available.
- Do not drop any tasks in this issue.
- Do not fail startup in this issue.
- Document how projects can avoid accidental duplicates with
  `__fast_domain_skip_task_collection__` or by avoiding re-exported task
  objects.

This keeps backward compatibility while making duplicate rows easier to
diagnose.

## Impact

- `src/fast_domain/invoke/loader.py` or `src/fast_domain/invoke/registry.py`
- `docs/guides/invoke/loader.md`
- Unit tests for duplicate detection

Affected behavior:

- Task discovery remains permissive.
- Duplicate task exports produce a warning.
- No task names are removed.

## Implementation Plan

1. Decide whether detection belongs in the loader or registry:
   - Loader has module context and can warn earlier.
   - Registry has final full task names and can detect duplicates in the API
     snapshot.
2. Implement duplicate detection by `id(task_obj)` with a map of task object id
   to full task names.
3. Warn only when the same object id appears under two or more names.
4. Keep warning text actionable and include the suggested
   `__fast_domain_skip_task_collection__` guard.
5. Add tests that intentionally re-export the same `Task` object and assert a
   warning is emitted.
6. Add tests that distinct task objects with the same function name in different
   namespaces do not trigger the object-identity warning.
7. Update loader docs with the duplicate export guidance.

## Acceptance Criteria

- Duplicate exports of the same `Task` object produce one clear warning.
- Intentional distinct tasks in different namespaces do not produce the object
  identity warning.
- Discovery output remains unchanged; no tasks are dropped.
- Docs explain the skip flag and re-export caveat.

## Test Plan

- `uv run pytest tests/unit_tests/invoke/test_loader.py tests/unit_tests/invoke/test_registry.py -q`
- Add a focused test using `caplog` for duplicate export warnings.
- `uv run ruff check src/fast_domain/invoke tests/unit_tests/invoke`
- `uv run issuekit check-encoding`
- `issuekit validate`

## Related Resources

- Issue #168: root-level operator task re-export and skip collection guard
- `src/fast_domain/invoke/loader.py`
- `src/fast_domain/invoke/registry.py`
- `docs/guides/invoke/loader.md`

## Handoff

- Summary: Implemented by codex via issuekit implement.

**Completed**: 2026-06-28

## Completion Notes

- Approved duplicate invoke task export warning implementation.
- Verification: `Ran registry/loader tests, ruff check for invoke sources and tests, issuekit check-encoding, and issuekit validate.`
