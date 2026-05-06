# Proposal #020: mine-js-monorepo auth login rate limit contract adoption

## Metadata

| Item | Value |
|------|---|
| ID | 020 |
| Target package | `mine-js-monorepo` |
| Type | `migration / contract / UX` |
| Status | `proposed` |
| Created | 2026-05-07 |
| Updated | 2026-05-07 |

---

## Summary

fast-domain now supports an opt-in upstream login rate limit in
`fast_domain.auth`. When mine-api enables it, excessive failed credential
attempts against `POST /auth/login` return HTTP `429` with `Retry-After` and
JSON `retry_after`.

mine-js-monorepo should update `mine-auth-client` and mine-dashboard login
routes so the frontend preserves this upstream contract instead of collapsing it
into a generic `500` or invalid-credentials-only response.

---

## Background

mine-dashboard originally raised the login rate limit concern. The rate limit
must be enforced by mine-api because mine-api validates credentials and can
cover direct API callers as well as dashboard traffic.

The dashboard still needs frontend and BFF handling:

- distinguish invalid credentials from upstream rate limiting
- preserve `Retry-After` for browser/client behavior
- show a user-facing retry message without leaking account existence
- keep generated or hand-written auth client types aligned with the API

---

## Current state and problem

### Current state

fast-domain side:

- `/auth/login` can return `429` when
  `config.auth.login_rate_limit_enabled=True`
- response header includes `Retry-After`
- JSON body includes `detail` and `retry_after`
- invalid credentials continue to return `400 LOGIN_BAD_CREDENTIALS`

mine-js-monorepo side:

- `packages/mine-auth-client` should preserve non-2xx auth status details.
- mine-dashboard login route should map upstream `429` to downstream `429`.
- current login error handling has historically focused on unauthorized or
  invalid credential outcomes.

### Problem

If mine-js-monorepo treats upstream `429` as a generic failure, users receive
the wrong feedback and automated clients cannot honor `Retry-After`. If it maps
all login failures to invalid credentials, rate limiting becomes hard to detect
and support.

---

## Proposed change

### Proposal

1. Extend `mine-auth-client` error handling so auth errors expose:

```ts
type MineAuthClientErrorPayload = {
  status: number;
  detail?: string;
  retry_after?: number;
  headers?: Headers;
};
```

Equivalent existing error classes are fine; the important contract is that
`status === 429`, `retry_after`, and `Retry-After` remain observable by callers.

2. Update login response/error handling in dashboard BFF routes:

- `apps/mine-dashboard/app/api/auth/login/route.ts`
- any shared auth route helper used by login

For upstream `429`, return downstream `429` with:

- `Retry-After` header when available
- JSON `retry_after` when available
- generic user-facing message

Suggested shape:

```ts
if (error.status === 429) {
  const retryAfter = error.retry_after ?? readRetryAfterHeader(error.headers);

  return NextResponse.json(
    {
      error: "Too many login attempts. Please try again later.",
      retry_after: retryAfter,
    },
    {
      status: 429,
      headers: retryAfter ? { "Retry-After": String(retryAfter) } : undefined,
    },
  );
}
```

3. Keep invalid credential handling separate:

- upstream `400 LOGIN_BAD_CREDENTIALS` should become the dashboard's existing
  invalid credential UX
- do not treat `429` as invalid credentials
- do not expose whether the submitted email exists

4. Update docs and tests:

- document the login `429` contract in mine-dashboard auth guide
- add route tests for upstream `429`
- add `mine-auth-client` tests for preserving `retry_after`

5. After mine-api updates its fast-domain dependency and OpenAPI schema,
   regenerate any generated types that include auth error responses.

### Non-goals

- Do not implement the brute-force counter in mine-dashboard.
- Do not block only browser-originated login attempts; direct API protection is
  handled by mine-api.
- Do not change token expiration handling from proposal #018.
- Do not reveal account existence in frontend messages.

---

## Impact

### Impact on target package

Expected mine-js-monorepo changes:

- `packages/mine-auth-client/src/index.ts`
- `packages/mine-auth-client/README.md`
- `apps/mine-dashboard/app/api/auth/login/route.ts`
- shared dashboard auth route helper, if login errors are centralized there
- mine-dashboard auth docs
- tests for auth client and login route `429` handling

Generated OpenAPI files may need updates after mine-api serves the new schema.

### Impact on fast-domain

fast-domain implementation is already complete in this change set. The contract
is documented in:

- `docs/guides/auth/README.md`
- `docs/guides/auth/client_guide.md`
- `docs/guides/auth/implementation_check.md`

### Impact on mine-py

mine-py must update its fast-domain dependency/submodule and enable the auth
rate limit settings in mine-api. That work is tracked separately in proposal
#019.

---

## Migration or rollout notes

Recommended rollout:

1. Merge fast-domain login rate limit support.
2. Update mine-py/mine-api to use the new fast-domain revision.
3. Enable Redis-backed login rate limiting in mine-api production config.
4. Update mine-js-monorepo auth client and dashboard login route handling.
5. Add tests for upstream `429` response propagation.
6. Regenerate generated API types after mine-api exposes the updated OpenAPI.
7. Deploy mine-dashboard after mine-api can return the new contract.

Compatibility note:

Dashboard handling can be merged before mine-api enables rate limiting. It
should be inert until upstream `429` responses appear.

---

## Related files

- `fast-domain/src/fast_domain/auth/api/routes/login.py`
- `fast-domain/src/fast_domain/auth/rate_limit.py`
- `fast-domain/docs/guides/auth/client_guide.md`
- `mine-js-monorepo/packages/mine-auth-client/src/index.ts`
- `mine-js-monorepo/packages/mine-auth-client/README.md`
- `mine-js-monorepo/apps/mine-dashboard/app/api/auth/login/route.ts`
- `mine-js-monorepo/apps/mine-dashboard/docs/guides/auth/README.md`
- `mine-js-monorepo/docs/proposals/007_mine_api_login_rate_limit.md`

---

## Discussion log

### 2026-05-07

- Client-side proposal for login rate limiting was reviewed.
- Server-side enforcement was accepted for fast-domain auth.
- mine-js-monorepo should preserve upstream `429` and `Retry-After` rather than
  implementing the counter itself.

---

## Decision

- Decision: Proposed
- Date: 2026-05-07
