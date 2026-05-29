---
id: 163
status: completed
priority: high
created: 2026-05-29
completed: 2026-05-29
title: Merge dependabot security and dependency updates
---

# Issue #163: Merge dependabot security and dependency updates

## Problem

A `git pull` surfaced several open dependabot branches that bump dependencies
for security and maintenance reasons. They are not yet integrated into `main`,
so the repository may carry known vulnerabilities until the bumps are reviewed
and merged.

Outstanding dependabot branches:

- `dependabot/uv/playwright-1.60.0` (playwright 1.60.0)
- `dependabot/uv/pytest-benchmark-gte-5.2.3-and-lt-6.0.0` (pytest-benchmark >=5.2.3,<6.0.0)
- `dependabot/uv/python-multipart-0.0.29` (python-multipart 0.0.29)
- `dependabot/uv/ruff-0.15.14` (ruff 0.15.14)
- `dependabot/uv/starlette-1.0.1` (starlette 1.0.1)

## Proposed Solution

Review each dependabot bump, confirm there are no breaking changes for this
repository, run the relevant tests, and merge the bumps into `main`. Prioritize
the security-relevant bumps (python-multipart, starlette) first.

## Impact

- `pyproject.toml` and `uv.lock` dependency pins
- runtime behavior that depends on starlette and python-multipart
- developer tooling (ruff lint rules, pytest-benchmark, playwright)

## Implementation Plan

1. Inspect each dependabot branch diff against `main`.
2. Update `pyproject.toml` / `uv.lock` to the bumped versions (or merge the
   branches) and resolve any lockfile conflicts.
3. Check changelogs for breaking changes, focusing on starlette 1.0.1 and
   python-multipart 0.0.29.
4. Run the test suite and relevant runtime E2E.
5. Merge into `main` and delete the integrated dependabot branches.

## Test Plan

- `uv run pytest`
- ruff lint passes with the new version
- relevant runtime E2E if starlette/python-multipart changes affect request
  handling

## Related Resources

- docs/guides/testing/README.md
- dependabot branches under `origin/dependabot/uv/*`

## Completion Notes

Completed on 2026-05-29.

Summary:

- Updated root dependency constraints and lock entries for python-multipart
  0.0.29, starlette 1.0.1, playwright 1.60.0, and ruff >=0.15.14.
- Updated repom dev dependency constraints for pytest-benchmark >=5.2.3 and
  ruff >=0.15.14, then advanced the fast-domain submodule pointer.
- Root uv resolution selected ruff 0.15.15, which satisfies and supersedes the
  dependabot lower-bound bump.
- Reviewed Starlette 1.0.1 release notes for the malformed Host header fix and
  confirmed python-multipart 0.0.29 package publication metadata on PyPI.

Verification:

- `uv lock --check`
- `uv lock --check` in `submod/repom`
- `uv run pytest` passed: 1113 passed, 11 skipped
- `uv run pytest tests/integration_tests -q` passed: 302 passed, 6 skipped
- `uv run ruff check src/fast_domain tests/integration_tests` passed
- `uv run pip-audit --progress-spinner off` reported no known vulnerabilities;
  local path packages basekit, fast-domain, and repom were skipped as expected
- `uv run pytest tests/unit_tests -q` in `submod/repom` loaded
  pytest-benchmark 5.2.3 and reached 290 passed, 4 skipped before stopping on
  pre-existing config env behavior unrelated to the dependency bump
