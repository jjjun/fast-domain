---
id: 190
status: completed
priority: low
created: 2026-06-28
completed: 2026-06-28
stage: done
title: Tighten invoke parameter metadata extraction
---

# Issue #190: Tighten invoke parameter metadata extraction

## Problem

`extract_task_parameter_metadata()` currently has to temporarily replace
`task_obj.help` before calling `task_obj.get_arguments()`. The function restores
the original value in a `finally` block and tests cover the non-mutation
contract, but the mutation is still easy to miss during maintenance.

This is not a current behavior bug. It is a maintainability cleanup after the
task metadata refactor.

## Proposed Solution

Make the temporary task help normalization explicit and harder to misuse.

Suggested approach:

1. Introduce a small private context manager or helper around the temporary
   `task_obj.help` replacement.
2. Keep `extract_task_parameter_metadata()` focused on mapping invoke
   `Argument` objects to `TaskParameterMetadata`.
3. Add or keep tests that verify:
   - string help is restored
   - dict help is restored
   - missing help is restored to its original state
   - parameter help is still extracted from dict help
4. Do not change the public `GET /tasks` payload shape.

## Impact

- `src/fast_domain/invoke/parameter_metadata.py`
- `tests/unit_tests/invoke/test_registry.py` or
  `tests/unit_tests/invoke/test_metadata.py`

## Constraints

- This issue should not broaden the parameter metadata schema.
- Do not add validation semantics to `kind`; it remains display metadata.
- Do not change invoke task execution behavior.

## Acceptance Criteria

- The temporary help mutation is isolated in one small helper or context
  manager.
- Existing parameter metadata output remains unchanged.
- Tests cover help restoration and parameter help extraction.

## Test Plan

- `uv run pytest tests/unit_tests/invoke/test_registry.py tests/unit_tests/invoke/test_metadata.py -q`
- `uv run ruff check src/fast_domain/invoke/parameter_metadata.py tests/unit_tests/invoke/test_registry.py tests/unit_tests/invoke/test_metadata.py`
- `uv run issuekit check-encoding`
- `issuekit validate`

## Related Resources

- Issue #183: Expose invoke task parameter metadata in tasks API
- Issue #184: Refactor invoke task metadata pipeline

## Handoff

- Summary: Implemented by codex via issuekit implement.

**Completed**: 2026-06-28

## Completion Notes

- Approved tighter invoke parameter metadata extraction with scoped help normalization.
- Verification: `Ran targeted invoke registry/metadata unit tests, related invoke unit and integration tests, ruff check for parameter metadata and related tests, issuekit check-encoding, and issuekit validate.`
