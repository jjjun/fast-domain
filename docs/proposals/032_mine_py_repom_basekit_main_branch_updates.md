# Proposal #032: Adopt basekit main branch update tasks in mine-py and repom

## Metadata

| Item | Value |
|------|---|
| ID | 032 |
| Target package | `mine-py / repom` |
| Type | `migration / guide` |
| Status | `proposed` |
| Created | 2026-05-19 |
| Updated | 2026-05-19 |

---

## Summary

`fast-domain` now uses `basekit` from the Git `main` branch in `tool.uv.sources`, while the lockfile still pins the resolved commit for reproducible installs. The update operation is handled by a VS Code task that runs `uv lock --upgrade-package basekit` and `uv sync`.

`mine-py` and `repom` should adopt the same workflow so all basekit consumers can update to the latest basekit main commit with one explicit task, without editing `pyproject.toml` on each refresh.

---

## Background

- `basekit` contains shared infrastructure used by `fast-domain`, `mine-py`, and `repom`.
- The previous workflow stored a specific `rev` in `pyproject.toml` and used a script to rewrite that revision.
- With uv, `branch = "main"` is the cleaner source declaration. The exact commit remains fixed in `uv.lock`, and updates happen explicitly with `uv lock --upgrade-package basekit`.

---

## Current state and problem

### Current state

- `fast-domain` has moved to:

```toml
[tool.uv.sources]
basekit = { git = "https://github.com/jjjun/basekit.git", branch = "main" }
```

- `fast-domain` exposes a VS Code task named `uv/basekit/update-main`.
- The task calls `scripts/update_basekit_rev.ps1`, which now only runs:

```powershell
uv lock --upgrade-package basekit
uv sync
```

- `repom` has been aligned in the `fast-domain` submodule checkout, but its standalone repository workflow should keep the same convention.
- `mine-py` still needs the same check and migration.

### Problem

- If each consumer keeps a different basekit update workflow, dependency refreshes become inconsistent.
- `rev` rewriting makes `pyproject.toml` noisy and treats an update operation as metadata editing.
- Without a common VS Code task, developers need to remember the uv command sequence per repository.

---

## Proposed change

### Proposal

- In `mine-py`, change the `basekit` source from `rev = "..."` to `branch = "main"` if it is currently revision-pinned.
- In `repom`, keep the same `branch = "main"` source declaration in the standalone repository.
- Add or update a VS Code task named `uv/basekit/update-main` in both repositories.
- Add or update `scripts/update_basekit_rev.ps1` in both repositories so it no longer edits `pyproject.toml`; it should only run:

```powershell
uv lock --upgrade-package basekit
uv sync
```

- Run `uv lock --upgrade-package basekit` once after the source declaration change so each repository's `uv.lock` records `?branch=main#<resolved_commit>`.

### Non-goals

- Do not remove lockfiles or make installs floating at runtime.
- Do not automatically update basekit on every normal server/test task.
- Do not change basekit release/versioning policy in this proposal.

---

## Impact

### Impact on target package

- `mine-py` and `repom` keep reproducible installs through `uv.lock`.
- Updating basekit becomes an explicit, repeatable VS Code task.
- Future basekit main updates no longer require editing `pyproject.toml`.

### Impact on fast-domain

- `fast-domain` is already aligned with this workflow.
- The remaining benefit is cross-repository consistency when coordinating basekit changes.

---

## Migration or rollout notes

1. Apply the source declaration change in each target repository.
2. Update the VS Code task label to `uv/basekit/update-main`.
3. Simplify the update script to lock and sync only.
4. Run `uv lock --upgrade-package basekit`.
5. Run `uv lock --check`.
6. Run the target repository's normal dependency-sensitive tests if basekit has changed behavior.

---

## Related files

- `fast-domain/pyproject.toml`
- `fast-domain/.vscode/tasks.json`
- `fast-domain/scripts/update_basekit_rev.ps1`
- `repom/pyproject.toml`
- `repom/.vscode/tasks.json`
- `repom/scripts/update_basekit_rev.ps1`
- `mine-py/pyproject.toml`
- `mine-py/.vscode/tasks.json`
- `mine-py/scripts/update_basekit_rev.ps1`

---

## Discussion log

### 2026-05-19

- Decided to use uv's `branch = "main"` Git source declaration.
- Decided to keep lockfile pinning and update explicitly with `uv lock --upgrade-package basekit`.
- `fast-domain` and the checked-out `repom` submodule were aligned first.

---

## Decision

<!--
- Decision: Accepted / Rejected / Withdrawn / Implemented
- Date:
- Related issue / PR:
-->
