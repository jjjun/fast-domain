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
implicitly. During verification, unit/integration tests passed in fast-domain.
Windows runtime E2E also exposed environment-specific issues around excluded
ports, console encoding, and YouTube purge file locks; the purge file-lock issue
has since been fixed in fast-domain Issue #124.

---

## Current state and problem

### Current state

- fast-domain no longer declares `python-jose`.
- fast-domain still uses `PyJWT` / `cryptography` for JWT handling.
- fast-domain now exposes `arq` as a valid optional extra in main dependencies.
- `httpx` is only declared once in fast-domain main dependencies.
- fast-domain no longer depends on `passlib`; password hashing now uses
  FastAPI Users' `pwdlib` based helper.
- `bcrypt 5.0.0` is resolved transitively through `pwdlib`.
- `poetry show --outdated --top-level` has no remaining output in fast-domain.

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
- If `mine-py` creates or verifies password hashes outside fast-domain helpers,
  update that code to use `pwdlib` or FastAPI Users' `PasswordHelper`.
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
- YouTube purge E2E should run with purge enabled after the fast-domain revision
  containing Issue #124 is adopted.

### Impact on fast-domain

- fast-domain keeps completed Issue #123 and Issue #124 as the source of truth
  for package cleanup and runtime purge verification.

---

## Migration or rollout notes

Suggested rollout order for `mine-py`:

1. Refresh the fast-domain dependency and lock in a branch.
2. Run import checks for `jose`, `arq`, `invoke`, and `httpx`.
3. Run auth login/JWT checks and asset media checks.
4. Run YouTube download E2E with purge enabled.
5. If Windows startup fails, set a non-excluded `FAST_DOMAIN_SERVER_PORT` and
   matching `--base-url`.

---

## Related files

- `fast-domain/pyproject.toml`
- `fast-domain/poetry.lock`
- `fast-domain/docs/issues/completed/123_dependency_inventory_update_and_cleanup.md`
- `fast-domain/docs/issues/completed/124_youtube_e2e_windows_purge_file_lock.md`
- `mine-py/pyproject.toml`

---

## Discussion log

### 2026-05-06

- fast-domain dependency refresh completed with unit/integration tests passing.
- `poetry run e2e all` required a non-excluded port and UTF-8 subprocess output.
- YouTube download modes passed with `--skip-purge`.
- Purge-enabled YouTube E2E failed on Windows file lock and was split into
  fast-domain Issue #124.
- Issue #124 was implemented. Purge-enabled YouTube E2E completed on Windows
  with `FAST_DOMAIN_SERVER_PORT=49156` and `PYTHONIOENCODING=utf-8`.
- fast-domain migrated password hashing from `passlib` to `pwdlib` and resolved
  `bcrypt 5.0.0`; legacy passlib-generated bcrypt and argon2 hashes are covered
  by regression tests.

---

## Decision

<!--
- Decision: Accepted / Rejected / Withdrawn / Implemented
- Date:
- Related issue / PR:
-->
