---
id: 169
status: completed
priority: medium
created: 2026-06-05
completed: 2026-06-05
stage: done
title: Upgrade pyjwt to 2.13.0 to clear 4 security advisories (Dependabot moderate)
---

# Issue #169: Upgrade pyjwt to 2.13.0 to clear 4 security advisories (Dependabot moderate)

## Problem

GitHub Dependabot reported 1 moderate vulnerability on the default branch
(alert https://github.com/jjjun/fast-domain/security/dependabot/27). Local
`uv run pip-audit` confirms the source: the locked **pyjwt 2.12.1** has 4 known
advisories, all fixed in **2.13.0**.

```
Name  Version ID             Fix Versions
----- ------- -------------- ------------
pyjwt 2.12.1  PYSEC-2026-175 2.13.0
pyjwt 2.12.1  PYSEC-2026-177 2.13.0
pyjwt 2.12.1  PYSEC-2026-178 2.13.0
pyjwt 2.12.1  PYSEC-2026-179 2.13.0
```

`pyjwt` is a **transitive** dependency (not in `[project.dependencies]`).
`uv tree --invert --package pyjwt` shows it is pulled in by:

- `fastapi-users[crypto]` (the JWT auth strategy fast-domain uses) -> fast-domain
- `redis` (via arq + fakeredis) -> fast-domain

### The 4 advisories (all fixed in pyjwt 2.13.0)

- **PYSEC-2026-175** (CVE-2026-48522, GHSA-993g-76c3-p5m4) - Low/Medium.
  `PyJWKClient` does not restrict URI schemes when fetching keys; a
  caller-influenced URL can reach `file://` / FTP / data URIs (SSRF / local
  file access surface).
- **PYSEC-2026-177** (CVE-2026-48524, GHSA-fhv5-28vv-h8m8) - Low.
  `PyJWKClient.get_signing_key()` issues an unthrottled fresh JWKS fetch for
  every unknown `kid`, enabling outbound-request amplification.
- **PYSEC-2026-178** (CVE-2026-48525, GHSA-w7vc-732c-9m39) - Low.
  Detached JWS with the unencoded-payload option accepts oversized Base64URL
  payloads -> CPU/memory DoS.
- **PYSEC-2026-179** (CVE-2026-48526, GHSA-xgmm-8j9v-c9wx) - higher impact
  (confidentiality/integrity). Improper JWK validation under HMAC algorithms
  lets an issuer public key be used as an HMAC secret (algorithm-confusion).

### Applicability to fast-domain (context, not a reason to skip)

fast-domain's auth uses fastapi-users with a local HMAC/secret-based JWT
strategy and does **not** use `PyJWKClient` / remote JWKS, so 175 and 177 are
likely not reachable in current code paths. 178 (detached JWS) is also not an
exercised path. 179 (JWK + HMAC algorithm confusion) is the one worth caring
about, but exposure is still limited. Regardless, the fix is a single patch
bump with no API change, so we patch rather than reason about reachability.

## Proposed Solution

Bump the locked `pyjwt` from 2.12.1 to 2.13.0. The existing constraints from
`fastapi-users[crypto]` and `redis` already permit it - confirmed with a
non-mutating dry run:

```
uv lock --upgrade-package pyjwt --dry-run
# Update pyjwt v2.12.1 -> v2.13.0   (94 packages resolved, no conflicts)
```

Lockfile-only is sufficient because pyjwt is transitive and 2.13.0 is the
latest, so the resolver already selects it. Adding a direct floor
(`pyjwt>=2.13.0` in `[project.dependencies]`) is optional defense-in-depth to
document the security minimum and guard a future fresh resolution; decide
during implementation. Prefer lockfile-only unless a floor is wanted.

## Impact

- `uv.lock` (pyjwt 2.12.1 -> 2.13.0)
- `pyproject.toml` `[project.dependencies]` - only if the optional floor is added
- No source changes expected because the PyJWT 2.13.0 bump is API-compatible.
  fast-domain does use PyJWT directly in `src/fast_domain/auth/jwt.py` and
  `src/fast_domain/auth/ops.py`; those direct auth/JWT call sites are covered by
  regression tests.

## Implementation Plan

1. `uv lock --upgrade-package pyjwt` (bumps only pyjwt in `uv.lock`).
2. `uv sync` to install 2.13.0 into the environment.
3. (Optional) add `pyjwt>=2.13.0` to `[project.dependencies]` if a floor is
   wanted; if added, re-run `uv lock` and confirm no other package moves.
4. Confirm no unintended lockfile churn: the diff should touch only the pyjwt
   entry (and the optional pyproject line).

## Test Plan

- `uv run pip-audit` -> no pyjwt advisories remain (the 3 first-party
  packages basekit/fast-domain/repom are expected "skipped: not on PyPI", not
  failures).
- `uv run pytest tests/integration_tests/test_create_admin_command.py tests/unit_tests/tasks/test_auth_tasks.py -q`
  plus any auth/JWT-touching tests, to confirm token issue/verify still works.
- `uv run pytest` (full regression).
- Manual: `uv run invoke server` still boots (smoke), since fastapi-users JWT
  auth depends on pyjwt.
- Runtime E2E: not applicable (no assets / YouTube / ffprobe surface touched).

## Related Resources

- Dependabot alert: https://github.com/jjjun/fast-domain/security/dependabot/27
- Advisories: PYSEC-2026-175/177/178/179
  (CVE-2026-48522/48524/48525/48526)
- pyjwt 2.13.0 release (fix version)
- Dependency sources: `fastapi-users[crypto]`, `redis` (via arq, fakeredis)
- Tooling already present: `pip-audit` in the `dev` dependency group

## Handoff

- Summary: Upgraded the transitive pyjwt lock entry from 2.12.1 to 2.13.0 and verified audit plus auth/JWT regression coverage.
- Branch: `main`
- Commit: `a6c37bc`

## Review Feedback

- P3: docs/issues/active/169_upgrade_pyjwt_to_2_13_0_for_security_advisories.md says "no pyjwt API used directly by fast-domain", but fast-domain imports and uses PyJWT directly in src/fast_domain/auth/jwt.py and src/fast_domain/auth/ops.py. Please update that Impact note to say no source changes are expected because the PyJWT 2.13.0 bump is API-compatible and direct auth/JWT call sites are covered by regression tests. Verification performed: uv tree --invert --package pyjwt, uv run python -c "import jwt; print(jwt.__version__)", uv run pip-audit, targeted auth/JWT pytest selection, uv run pytest -q, uv run issuekit check-encoding, issuekit validate.

## Handoff

- Summary: Updated the impact note to acknowledge direct PyJWT call sites and their regression coverage while keeping the PyJWT 2.13.0 lockfile upgrade unchanged.
- Branch: `main`
- Commit: `51cf0dc`

**Completed**: 2026-06-05

## Completion Notes

- Approved by codex.
- Verification: `Reviewed resubmitted issue 169. The previous Impact note now correctly acknowledges direct PyJWT call sites in src/fast_domain/auth/jwt.py and src/fast_domain/auth/ops.py, and states the 2.13.0 bump is API-compatible with regression coverage. Rechecked that only the issue document changed after the prior review, with no additional uv.lock or pyproject.toml changes. Verified uv run issuekit check-encoding and issuekit validate pass.`
