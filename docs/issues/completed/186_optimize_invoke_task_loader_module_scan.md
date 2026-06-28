---
id: 186
status: completed
priority: medium
created: 2026-06-28
completed: 2026-06-28
stage: done
title: Optimize invoke task loader module scan
---

# Issue #186: Optimize invoke task loader module scan

## Problem

The invoke task loader scans `sys.modules` once for each configured task
package:

```python
for package_name in package_names:
    for module_name in list(sys.modules.keys()):
        if not module_name.startswith(package_name):
            continue
```

This is `len(package_names) * len(sys.modules)` string checks. It runs during
task collection for CLI, task registry refresh, API startup registry build, and
Arq worker build. The cost is usually acceptable for small projects, but
downstream projects with many dependencies and many task packages can pay this
cost repeatedly during startup or manual registry refresh.

Past issue #127 identified this as a deferred performance item.

## Proposed Solution

Make the module scan one-pass per task collection.

Suggested approach:

1. Normalize task package names once.
2. Iterate over `sys.modules.items()` once.
3. For each module, determine the matching package prefix.
4. Group modules by task package.
5. Preserve the current collection naming behavior for root modules, nested
   modules, skipped modules, and namespace names.

If `basekit.discovery.import_from_packages()` can return imported module names
in the future, that would be better. For this issue, keep the change local to
fast-domain unless a basekit API already exists.

## Impact

- `src/fast_domain/invoke/loader.py`
- Unit tests for loader behavior
- Arq worker tests that assert task discovery call counts

Affected behavior should be unchanged:

- Task names remain the same.
- Namespace construction remains the same.
- `__fast_domain_skip_task_collection__` remains honored.
- Import failure logging remains unchanged.

## Implementation Plan

1. Add a helper that returns modules grouped by configured task package using a
   single `sys.modules` pass.
2. Replace the nested package/module loop in `_load_tasks_from_packages()` with
   the grouped result.
3. Preserve ordering. The safest initial ordering is configured package order,
   then `sys.modules` insertion order within each package group.
4. Keep relative-name handling unchanged.
5. Keep `tasks` root package matching behavior unchanged. Be careful that a
   package named `tasks` should not accidentally match unrelated modules such as
   `tasks_extra`.
6. Add tests for multiple packages, nested packages, root tasks package, and
   skipped modules.
7. Run loader, invoke, and Arq worker tests.

## Acceptance Criteria

- `_load_tasks_from_packages()` does not perform a full `sys.modules` scan once
  per package.
- Existing task discovery names are preserved.
- Existing namespace merge behavior is preserved.
- `__fast_domain_skip_task_collection__` is still honored.
- Arq worker build still resolves invoke tasks once in the normal path.

## Test Plan

- `uv run pytest tests/unit_tests/invoke/test_loader.py tests/unit_tests/invoke/test_ops_tasks.py -q`
- `uv run pytest tests/unit_tests/arq/test_worker_builder.py tests/unit_tests/arq/test_invoke_bridge.py -q`
- Add focused loader unit tests for the new grouping helper.
- `uv run ruff check src/fast_domain/invoke/loader.py tests/unit_tests/invoke/test_loader.py`
- `uv run issuekit check-encoding`
- `issuekit validate`

## Related Resources

- Issue #095: Arq refactoring for duplicate task discovery
- Issue #127: arq / invoke refactoring inventory
- `src/fast_domain/invoke/loader.py`
- `src/fast_domain/arq/worker_builder.py`

## Handoff

- Summary: Implemented by codex via issuekit implement.

**Completed**: 2026-06-28

## Completion Notes

- Approved one-pass invoke task module grouping.
- Verification: `Ran loader and ops task tests, Arq worker builder and invoke bridge tests, and ruff check for loader sources/tests.`
