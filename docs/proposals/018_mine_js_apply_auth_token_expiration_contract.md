# Proposal #018: mine-js-monorepo auth token expiration contract adoption

## Metadata

| Item | Value |
|------|---|
| ID | 018 |
| Target package | `mine-js-monorepo` |
| Type | `migration / contract / docs` |
| Status | `proposed` |
| Created | 2026-05-07 |
| Updated | 2026-05-07 |

---

## Summary

fast-domain now exposes explicit access-token expiration metadata from
`POST /auth/login` while keeping JWT `exp` as the source of truth. Successful
login responses include `expires_in` and `expires_at` in addition to the
existing `access_token` and `token_type` fields.

mine-js-monorepo should adopt this response contract in `mine-auth-client` and
mine-dashboard so the dashboard HTTPOnly `access_token` cookie lifetime matches
the actual JWT lifetime. During rollout, client code should keep JWT `exp`
decode as a fallback because generated OpenAPI clients or deployed mine-api
instances may lag behind the fast-domain update.

---

## Background

mine-dashboard stores the mine-api `access_token` in an HTTPOnly cookie. Before
this contract, the dashboard had to choose a fixed cookie lifetime or decode the
JWT itself. A fixed lifetime can outlive the token and leave users with an
expired cookie, causing repeated middleware or `/api/auth/me` rejection.

fast-domain has implemented the server-side contract in the auth feature:

- `TokenResponse` includes `expires_in` and `expires_at`
- `/auth/login` returns those fields
- `expires_at` is derived from the JWT `exp` claim
- `expires_in` is derived from the same `exp` at response creation time
- JWT `exp` remains the source of truth for local validation

This proposal is a downstream adoption note for mine-js-monorepo.

---

## Current state and problem

### Current state

fast-domain side:

- `POST /auth/login` returns:
  - `access_token`
  - `token_type`
  - `expires_in`
  - `expires_at`
- `/auth/register` still returns user data, not a token.

mine-js-monorepo side:

- `packages/mine-auth-client` currently types login responses as
  `access_token` and `token_type` only.
- `apps/mine-dashboard/lib/authRouteSecurity.ts` currently sets a fixed
  `access_token` cookie `maxAge`.
- `apps/mine-dashboard/app/api/auth/register/route.ts` registers the user and
  then performs login, so token expiration handling belongs to the follow-up
  login response, not the mine-api register response.

### Problem

The dashboard cookie can remain valid longer than the JWT or expire earlier
than the JWT. The cookie lifetime should be driven by the server token
contract, with JWT `exp` fallback for compatibility.

---

## Proposed change

### Proposal

1. Update `packages/mine-auth-client` login response types:

```ts
export interface MineLoginResponse {
  access_token: string;
  token_type: string;
  expires_in?: number | null;
  expires_at?: string | null;
}
```

2. Carry expiration metadata through the shared session object where useful:

```ts
export interface MineAuthSession {
  accessToken: string;
  tokenType: string;
  user: MineAuthUser;
  expiresIn?: number | null;
  expiresAt?: string | null;
}
```

3. Update dashboard cookie handling to prefer server metadata:

- use `expires_in` when it is a positive number
- otherwise derive max age from `expires_at`
- otherwise decode JWT `exp` as a compatibility fallback
- reject or use a short conservative fallback for malformed tokens, depending
  on the existing route behavior

4. Update these dashboard routes:

- `apps/mine-dashboard/app/api/auth/login/route.ts`
- `apps/mine-dashboard/app/api/auth/register/route.ts`
- `apps/mine-dashboard/lib/authRouteSecurity.ts`

5. Add tests that verify `Set-Cookie: Max-Age` aligns with token expiration:

- login route with `expires_in`
- login route with only `expires_at`
- login route with JWT `exp` fallback
- register route, because it logs in after registration

6. After mine-api runs with the updated fast-domain dependency, regenerate
OpenAPI-derived types:

- `packages/mine-server-agent/src/generated/openapi.ts`
- any generated API type wrappers that expose `TokenResponse`

### Non-goals

- Do not require mine-api `/auth/register` to return an access token.
- Do not remove JWT `exp` fallback until all deployed mine-api environments are
  known to return `expires_in` and `expires_at`.
- Do not use framework-level `recommended_issuer` or `recommended_audience` as
  client validation settings. Client docs should continue to use the effective
  mine-api values: `issuer = mine-api`, `audience = mine-dashboard`.

---

## Impact

### Impact on target package

mine-js-monorepo should update:

- `packages/mine-auth-client/src/index.ts`
- `packages/mine-auth-client/README.md`
- `apps/mine-dashboard/lib/authRouteSecurity.ts`
- `apps/mine-dashboard/app/api/auth/login/route.ts`
- `apps/mine-dashboard/app/api/auth/register/route.ts`
- `apps/mine-dashboard/docs/guides/auth/README.md`
- `docs/issues/active/226_mine_dashboard_auth_cookie_exp_alignment.md`
- generated OpenAPI types after mine-api exposes the updated schema

### Impact on fast-domain

The fast-domain implementation is already complete in this change set. The
contract is documented in:

- `docs/guides/auth/README.md`
- `docs/guides/auth/client_guide.md`
- `docs/guides/auth/implementation_check.md`

### Impact on mine-py

No mine-py application code change is required for this contract. mine-py uses
fast-domain through `submod/fast-domain`, so it must update that submodule or
dependency reference to a fast-domain revision that includes this proposal's
server-side implementation.

After updating the dependency, verify mine-api login once:

```bash
poetry run invoke auth.doctor --expected-issuer mine-api --expected-audience mine-dashboard --strict
```

Then confirm `POST /auth/login` returns `expires_in` and `expires_at`.

---

## Migration or rollout notes

Recommended rollout:

1. Merge and publish the fast-domain server contract.
2. Update mine-py `submod/fast-domain` or dependency pin to include the new
   contract.
3. Run mine-api and confirm `/auth/login` response shape and JWT `exp`.
4. Update mine-js-monorepo `mine-auth-client` types and dashboard cookie logic.
5. Keep JWT `exp` fallback until all first-party mine-api deployments return
   expiration metadata.
6. Regenerate OpenAPI types from the updated mine-api OpenAPI schema.
7. Add route tests for login/register `Set-Cookie: Max-Age` behavior.

---

## Related files

- `fast-domain/src/fast_domain/auth/schemas.py`
- `fast-domain/src/fast_domain/auth/api/routes/login.py`
- `fast-domain/src/fast_domain/auth/jwt.py`
- `mine-js-monorepo/packages/mine-auth-client/src/index.ts`
- `mine-js-monorepo/apps/mine-dashboard/lib/authRouteSecurity.ts`
- `mine-js-monorepo/apps/mine-dashboard/app/api/auth/login/route.ts`
- `mine-js-monorepo/apps/mine-dashboard/app/api/auth/register/route.ts`
- `mine-js-monorepo/docs/issues/active/226_mine_dashboard_auth_cookie_exp_alignment.md`

---

## Discussion log

### 2026-05-07

- fast-domain accepted the client-side request for explicit access-token
  expiration metadata.
- Server implementation derives `expires_at` and `expires_in` from JWT `exp`.
- mine-js-monorepo should adopt the fields while keeping JWT `exp` fallback for
  gradual deployment compatibility.
- mine-py only needs to update its fast-domain dependency/submodule to pick up
  the runtime contract.

---

## Decision

- Decision: Proposed
- Date: 2026-05-07
