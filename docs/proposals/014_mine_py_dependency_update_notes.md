# Proposal #014: mine-py dependency update notes for fast-domain refresh

## Metadata

| Item | Value |
|------|---|
| ID | 014 |
| Target package | `mine-py` |
| Type | `migration` |
| Status | `proposed` |
| Created | 2026-05-06 |
| Updated | 2026-05-06 |

---

## Summary

This note records downstream checks for applying the fast-domain dependency
refresh from Issue #123 to `mine-py`. The fast-domain update removed unused
`python-jose`, moved `arq` into a valid optional extra, refreshed the lock, and
updated runtime/test dependencies including FastAPI, Starlette, httpx, arq,
invoke, uvicorn, psutil, asyncpg, python-multipart, and pytest-cov.

`mine-py` should treat this as a migration checklist rather than a required code
change list. Most impact should come from dependency resolution and E2E runtime
environment differences.

---

## Background

fast-domain is used by `mine-py`, so dependency cleanup can remove transitive
packages or alter runtime behavior that `mine-py` may have been relying on
implicitly. During verification, unit/integration tests passed in fast-domain,
but Windows runtime E2E exposed environment-specific issues around excluded
ports, console encoding, and YouTube purge file locks.

---

## Current state and problem

### Current state

- fast-domain no longer declares `python-jose`.
- fast-domain still uses `PyJWT` / `cryptography` for JWT handling.
- fast-domain now exposes `arq` as a valid optional extra in main dependencies.
- `httpx` is only declared once in fast-domain main dependencies.
- `bcrypt` remains on 4.x intentionally because `passlib 1.7.4` compatibility
  needs a separate migration before adopting bcrypt 5.x.

### Problem

`mine-py` may rely on transitive packages installed through fast-domain. It may
also run runtime E2E on Windows where the default port or stdout encoding can
block server startup.

---

## Proposed change

### Proposal

- If `mine-py` imports `jose` directly, add an explicit `python-jose` dependency
  in `mine-py` or migrate the code to `PyJWT` / `cryptography`.
- If `mine-py` uses ARQ workers, cron tasks, YouTube download tasks, or async
  enqueue through fast-domain, install fast-domain with the `arq` extra or keep
  an explicit `arq` dependency in `mine-py`.
- Run auth, asset media, invoke task, ARQ worker, and YouTube download checks
  after adopting the updated fast-domain lock.
- Do not move to `bcrypt 5.x` until fast-domain has completed a passlib/pwdlib
  migration plan and verified legacy hash compatibility.
- On Windows runtime E2E, set:
  - `FAST_DOMAIN_SERVER_PORT` to a port outside excluded ranges.
  - `--base-url` to the same port.
  - `PYTHONIOENCODING=utf-8` when subprocess output contains non-ASCII symbols.

### Non-goals

- This proposal does not require `mine-py` to change its domain asset model.
- This proposal does not change the fast-domain API contract.

---

## Impact

### Impact on target package

- Potential dependency declaration changes if `mine-py` relied on transitive
  `python-jose` or `arq`.
- Potential CI/environment changes for Windows E2E.
- YouTube purge E2E may need to wait for fast-domain Issue #124 if `mine-py`
  reproduces the same Windows file lock.

### Impact on fast-domain

- fast-domain should keep Issue #123 and Issue #124 as the source of truth for
  package cleanup and runtime purge verification.

---

## Migration or rollout notes

Suggested rollout order for `mine-py`:

1. Refresh the fast-domain dependency and lock in a branch.
2. Run import checks for `jose`, `arq`, `invoke`, and `httpx`.
3. Run auth login/JWT checks and asset media checks.
4. Run YouTube download E2E with purge disabled first.
5. Run purge-enabled E2E after Issue #124 is resolved, or document the Windows
   file-lock risk if it remains environment-specific.

---

## Related files

- `fast-domain/pyproject.toml`
- `fast-domain/poetry.lock`
- `fast-domain/docs/issues/active/123_dependency_inventory_update_and_cleanup.md`
- `fast-domain/docs/issues/active/124_youtube_e2e_windows_purge_file_lock.md`
- `mine-py/pyproject.toml`

---

## Discussion log

### 2026-05-06

- fast-domain dependency refresh completed with unit/integration tests passing.
- `poetry run e2e all` required a non-excluded port and UTF-8 subprocess output.
- YouTube download modes passed with `--skip-purge`.
- Purge-enabled YouTube E2E failed on Windows file lock and was split into
  fast-domain Issue #124.

---

## Decision

<!--
- Decision: Accepted / Rejected / Withdrawn / Implemented
- Date:
- Related issue / PR:
-->
