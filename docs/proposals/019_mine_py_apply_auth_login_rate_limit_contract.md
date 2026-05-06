# Proposal #019: mine-py auth login rate limit contract adoption

## Metadata

| Item | Value |
|------|---|
| ID | 019 |
| Target package | `mine-py` |
| Type | `migration / contract / operations` |
| Status | `proposed` |
| Created | 2026-05-07 |
| Updated | 2026-05-07 |

---

## Summary

fast-domain now provides an opt-in login rate limit contract in
`fast_domain.auth`. When enabled, `POST /auth/login` blocks excessive failed
credential attempts before password verification and returns HTTP `429` with
`Retry-After` and JSON `retry_after`.

mine-py should adopt this by updating its fast-domain dependency/submodule and
enabling the new auth configuration in mine-api production-like environments.
No mine-py application route logic should be needed because mine-api delegates
auth routes to fast-domain.

---

## Background

mine-dashboard requested production login rate limiting for brute-force
resistance. The correct enforcement point is the API that validates
credentials, not the dashboard or browser client. mine-api uses fast-domain auth
routes, so the shared implementation belongs in fast-domain and the mine-py
side should only wire configuration and deployment settings.

fast-domain has implemented:

- `AuthConfig` login rate limit settings
- memory and Redis fixed-window stores
- pre-password-verification block checks in `/auth/login`
- failed credential counters for email, IP, and email+IP
- `429` response with `Retry-After` header and `retry_after` body
- generic response detail that does not reveal whether an email exists

---

## Current state and problem

### Current state

mine-py currently consumes fast-domain through its dependency/submodule.
Existing auth routes are provided by `fast_domain.auth`.

mine-py already has Redis-related runtime configuration for Arq in some
environments, but login rate limiting should use explicit auth settings instead
of implicitly depending on Arq being enabled.

### Problem

Without a shared upstream login rate limit, repeated credential failures are
limited only by network and password verification cost. Implementing this only
in mine-dashboard would miss direct API clients and would not coordinate across
dashboard instances.

---

## Proposed change

### Proposal

1. Update mine-py `submod/fast-domain` or dependency pin to a fast-domain
   revision that includes proposal #019's server-side implementation.

2. Enable auth login rate limiting in mine-api production config:

```python
def hook_config(config):
    config.auth.login_rate_limit_enabled = True
    config.auth.login_rate_limit_store = "redis"
    config.auth.login_rate_limit_redis_url = os.environ["MINE_AUTH_RATE_LIMIT_REDIS_URL"]
    config.auth.login_rate_limit_window_seconds = 300
    config.auth.login_rate_limit_max_failed_by_email = 10
    config.auth.login_rate_limit_max_failed_by_ip = 50
    config.auth.login_rate_limit_max_failed_by_email_ip = 5
    return config
```

3. Keep local development and tests conservative:

- use `login_rate_limit_enabled=False` when rate limiting is not under test
- or use `login_rate_limit_store="memory"` for local manual checks

4. Ensure Redis connectivity is configured independently of Arq:

- do not require `config.arq.enable=True`
- do not reuse Arq enablement as the auth rate limit switch
- using the same Redis instance is acceptable if DB/key namespace isolation is
  acceptable for the deployment

5. Add or update mine-py runtime documentation so operators know:

- rate limit is opt-in
- production should use a shared store
- `X-Forwarded-For` should be trusted only behind a sanitizing proxy

### Non-goals

- Do not implement mine-py-specific login throttling middleware.
- Do not change `/auth/login` invalid credential status from fast-domain's
  existing `400 LOGIN_BAD_CREDENTIALS`.
- Do not make Arq Redis settings the implicit auth rate limit store.
- Do not require mine-py to expose a custom dashboard-facing error shape.

---

## Impact

### Impact on target package

Expected mine-py changes:

- update `submod/fast-domain` or dependency pin
- update `src/mine_py/config_hook.py` or environment-specific config hook
- add deployment env var such as `MINE_AUTH_RATE_LIMIT_REDIS_URL`
- document production Redis requirement for login rate limiting

Optional mine-py verification:

- add a narrow integration check that confirms repeated wrong-password login
  attempts return `429`
- verify the response includes `Retry-After` and `retry_after`

### Impact on fast-domain

fast-domain implementation is already complete in this change set. The active
contract is documented in:

- `docs/guides/auth/README.md`
- `docs/guides/auth/client_guide.md`
- `docs/guides/auth/implementation_check.md`

### Impact on mine-js-monorepo

mine-js-monorepo must preserve upstream `429` responses from mine-api and show a
rate-limit aware login error. That work is tracked separately in proposal #020.

---

## Migration or rollout notes

Recommended rollout:

1. Merge fast-domain login rate limit support.
2. Update mine-py to the fast-domain revision containing this change.
3. Add `MINE_AUTH_RATE_LIMIT_REDIS_URL` to production-like environments.
4. Enable `config.auth.login_rate_limit_enabled=True` with Redis store.
5. Deploy mine-api.
6. Verify repeated failed login attempts return `429`.
7. Update mine-js-monorepo to preserve and display rate-limit responses.

Suggested manual verification:

```bash
curl -i -X POST "$MINE_API_URL/auth/login" \
  -H "Content-Type: application/x-www-form-urlencoded" \
  --data "username=user@example.com&password=wrong-password"
```

Repeat until the configured threshold is reached. The blocked response should
include:

- status `429`
- `Retry-After` header
- JSON `retry_after`

---

## Related files

- `fast-domain/src/fast_domain/auth/config.py`
- `fast-domain/src/fast_domain/auth/rate_limit.py`
- `fast-domain/src/fast_domain/auth/api/routes/login.py`
- `fast-domain/docs/guides/auth/README.md`
- `mine-py/src/mine_py/config_hook.py`
- `mine-py/submod/fast-domain`

---

## Discussion log

### 2026-05-07

- Client-side proposal for login rate limiting was reviewed.
- Enforcement was assigned to upstream API auth rather than dashboard-only code.
- fast-domain implemented the shared auth contract.
- mine-py should adopt by dependency update plus config/deployment wiring.

---

## Decision

- Decision: Proposed
- Date: 2026-05-07
