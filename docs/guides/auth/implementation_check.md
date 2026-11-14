# Authentication Implementation Check

Last updated: 2026-09-29

## Current Structure

### Core auth
- User model: `src/fast_domain/auth/models.py`
- schemas: `src/fast_domain/auth/schemas.py`
- role hierarchy: `src/fast_domain/auth/roles.py`
  - `ROLE_RANK` is the single role-hierarchy definition; `role_satisfies(user_role,
    required_role)` implements the threshold check
  - `User.has_role` and `StreamAuthUser.has_role` both delegate to `role_satisfies`
    after normalizing a `UserRole` argument to its string value
  - `is_admin_equivalent_role(role, default_admin_role)` lives here; a
    backward-compatible wrapper remains importable from
    `fast_domain.auth.normalization`
- mounts: `src/fast_domain/auth/mounts.py`
  - `GoogleSignupProfile`, `TenantMount`, `ResolvedAuthMount`, and the
    `resolve_default_mount` / `resolve_tenant_mount` / `resolve_all_mounts` /
    `find_tenant_mount` / `resolve_mount_for_path` / `resolve_mount` module
    functions that take an `AuthConfig`
  - `AuthConfig`'s same-named methods are one-line delegations to these
    functions; `GoogleSignupProfile` / `TenantMount` stay importable from
    `fast_domain.auth.config` through a re-export
- backend: `src/fast_domain/auth/backend.py`
  - `configure_auth()` rebuilds a per-mount registry (default tenant plus every
    `config.auth.tenant_mounts` entry) into `AuthMount` runtime bindings
  - `AuthMount` composes a `ResolvedAuthMount` (as `.settings`) with the
    per-mount callables; its `tenant` / `base_path` / `cookie_name` /
    `csrf_cookie_name` / `allow_user_registration` / `default_user_role` /
    `login_endpoint` / `logout_endpoint` / `token_url` are read-only property
    passthroughs to `.settings` rather than duplicated fields
  - `get_auth_mount(tenant=None)` returns one mount's runtime bindings
  - `get_current_active_user_for(tenant)` / `get_current_optional_user_for(tenant)`
    return stable, tenant-bound dependencies (mirrors the default-tenant
    `current_active_user` / `current_user_optional` module functions)
  - `get_jwt_strategy(tenant=None)` is cached per tenant; `apply_login_cookie(...,
    mount)` / `clear_auth_cookie(..., mount)` and `apply_csrf_cookie(...,
    mount)` / `clear_csrf_cookie(..., mount)` take the mount and use its
    cookie names — the only `set_cookie` / `delete_cookie` call sites in
    `fast_domain.auth`
  - `iter_auth_mounts()` / `find_auth_mount_for_path(path)` read the mount
    registry built by `configure_auth()`; `CookieCSRFMiddleware` uses these
    instead of re-resolving `config.auth` on every request
- config: `src/fast_domain/auth/config.py`
  - `AuthConfig.validate_production_safety()` is a thin wrapper over
    `fast_domain.auth.validation.collect_auth_config_issues()`
- runtime config access: `src/fast_domain/auth/_config.py`
  - `load_auth_runtime()` returns the global `AuthRuntimeConfig` or raises;
    every call site treats a missing/broken config as fatal (no silent default)
- validation: `src/fast_domain/auth/validation.py`
  - splits the production-safety checks into one function per category
    (`secret`, `keys`, `transport`, `cookie`, `csrf`, `registration`, `google`,
    `google_profiles`, `tenant`, `tenant_mounts`), each returning a list of
    `ConfigIssue` instead of appending to a free-text message list
  - `configure_auth()` is the single runtime validation point; per-request
    code paths (`get_jwt_strategy()`, `CookieCSRFMiddleware`) do not re-validate
- manager: `src/fast_domain/auth/manager.py`
  - `TenantScopedUserDatabase` — `SQLAlchemyUserDatabase` subclass scoping
    `get` / `get_by_email` / `create` to one tenant
  - `build_user_manager(user_db)` — the single `UserManager(...)` construction
    site, reading the runtime secret and password helper once
  - `get_user_db_for(tenant)` / `get_user_manager_for(tenant)` — factories
    returning FastAPI dependencies bound to an explicit tenant, the latter
    built on `build_user_manager`
  - `get_user_db` / `get_user_manager` — the default-tenant instances
    (`config.auth.tenant`, resolved per call so a reconfigured tenant is
    honored) used by every existing `Depends(get_user_manager)` call site;
    `get_user_manager` still depends on `get_user_db` directly (rather than on
    `get_user_manager_for`) so the test client's `get_user_db` override keeps
    reaching it
- rate limit: `src/fast_domain/auth/rate_limit.py` keeps the subject/decision
  types and the reserve/release/success functions; the in-memory and Redis stores
  (`RateLimitStore`, `InMemoryRateLimitStore`, `RedisRateLimitStore`,
  `reset_rate_limit_store`) live in `src/fast_domain/auth/rate_limit_store.py`
  and are re-exported from `rate_limit.py`
- Google sign-in service: `src/fast_domain/auth/google_signin.py` — identity
  resolution, provisioning, and login completion behind explicit arguments
  (session, mount, auth config, identity, rate-limit subject, signup
  settings); `api/routes/google.py` keeps only the two route handlers, which
  call into this service
- API package: `src/fast_domain/auth/api/routes/`
  - router assembly: `src/fast_domain/auth/api/routes/__init__.py`
  - login/logout: `src/fast_domain/auth/api/routes/login.py`
  - public registration: `src/fast_domain/auth/api/routes/register.py`
  - admin user management: `src/fast_domain/auth/api/routes/admin.py`
  - profile: `src/fast_domain/auth/api/routes/profile.py`
  - JWKS: `src/fast_domain/auth/api/routes/jwks.py`
  - Google ID token / authorization-code sign-in: `src/fast_domain/auth/api/routes/google.py`
  - shared helpers: `src/fast_domain/auth/api/routes/_shared.py`
- dependencies: `src/fast_domain/auth/dependencies.py`

### Default admin creation
- script: `src/fast_domain/auth/scripts/create_admin.py`
- Invoke task: `src/fast_domain/auth/tasks/auth.py`
- Invoke name: `auth.create-admin`
- guide: [default_user_creation.md](./default_user_creation.md)

### JWT ops
- service package: `src/fast_domain/auth/ops/`
  - `keys.py` — RS256 key generation/application and token secret bootstrap
  - `status.py` — `build_auth_status` / `format_status_lines` and the
    `default_auth_issuer` / `default_auth_audience` / `default_auth_package_name`
    naming helpers
  - `doctor.py` — `run_auth_doctor` / `format_diagnostics` and their diagnostic helpers
  - `snippets.py` — `config_hook.py` snippet formatting
  - `ops/__init__.py` re-exports the full public surface (`default_key_paths`,
    `apply_rs256_key_files`, `resolve_or_create_token_secret`,
    `default_auth_key_id`, `build_auth_status`, `run_auth_doctor`, etc.), so
    `from fast_domain.auth.ops import ...` keeps working unchanged
- Invoke tasks: `src/fast_domain/auth/tasks/auth.py`
- Invoke names:
  - `auth.status`
  - `auth.doctor`
  - `auth.generate-rs256-keypair`

## Current Auth Policy

### Authentication

`fast_domain.auth` uses FastAPI Users for:

- login
- token and cookie transport
- current user dependencies
- password hashing and user manager flow

### Authorization

Authorization is now centered on fast-domain's `role` field.

- `User.role` is the primary authorization source
- the built-in routers use `get_current_user_with_role("admin")` and
  `require_admin` as the main enforcement helpers; `require_tenant(...)` /
  `require_tenant_role(...)` enforce on a specific tenant mount
- `is_superuser` remains on the model for DB / FastAPI Users compatibility
- new fast-domain authorization logic must not depend on `is_superuser`

### Public registration

Public registration is limited to general users.

- endpoint: `POST /auth/register`
- request schema: `PublicUserCreate`
- role input is not accepted as part of the public contract
- created users are normalized to `config.auth.default_user_role`

### Admin user management

Admin-managed user operations are exposed through fast-domain specific endpoints.

- `POST /auth/admin/users`
- `GET /auth/admin/users`
- `PATCH /auth/admin/users/{user_id}`
- `DELETE /auth/admin/users/{user_id}`

These endpoints are protected by `Depends(require_admin)` and therefore follow role-based authorization.

- `DELETE` returns `204` with no body, `404 USER_NOT_FOUND` for an unknown id, and `400 ADMIN_SELF_DELETE_NOT_ALLOWED` when the admin deletes their own account.

## AuthConfig Fields In Active Use

- `auth.enable`
- `auth.secret_key`
- `auth.algorithm`
- `auth.access_token_expire_minutes`
- `auth.access_token_issuer`
- `auth.access_token_audience`
- `auth.access_token_include_iat`
- `auth.access_token_include_role`
- `auth.private_key`
- `auth.public_key`
- `auth.key_id`
- `auth.jwks_enabled`
- `auth.jwks_path`
- `auth.jwks_cache_control`
- `auth.enable_bearer`
- `auth.enable_cookie`
- `auth.cookie_name`
- `auth.cookie_secure`
- `auth.cookie_httponly`
- `auth.cookie_samesite`
- `auth.csrf_enabled`
- `auth.csrf_cookie_name`
- `auth.csrf_trusted_origins`
- `auth.csrf_token_ttl_seconds`
- `auth.csrf_trust_forwarded_origin`
- `auth.default_user_role`
- `auth.allow_user_registration`
- `auth.allow_user_registration_in_production`
- `auth.login_rate_limit_enabled`
- `auth.login_rate_limit_window_seconds`
- `auth.login_rate_limit_max_failed_by_email`
- `auth.login_rate_limit_max_failed_by_ip`
- `auth.login_rate_limit_max_failed_by_email_ip`
- `auth.rate_limit_store`
- `auth.rate_limit_redis_url`
- `auth.login_rate_limit_trust_forwarded_for` — only for servers that do not resolve proxy headers themselves; see [Login Rate Limit Contract Notes](#login-rate-limit-contract-notes)
- `auth.login_rate_limit_detail`
- `auth.default_admin_email`
- `auth.default_admin_password`
- `auth.default_admin_role`
- `auth.base_path`
- `auth.tenant`
- `auth.tenant_mounts` — list of `TenantMount`; see [Tenants guide](./tenants.md)
- `auth.google_client_id`
- `auth.google_client_secret`
- `auth.google_token_endpoint`
- `auth.google_allowed_redirect_uris`
- `auth.google_allowed_domains`
- `auth.google_require_nonce`
- `auth.google_jwks_url`
- `auth.google_jwks_cache_seconds`
- `auth.google_signup_profiles` — list of `GoogleSignupProfile`; the only way to mount Google sign-in

Removed fields (no longer in `AuthConfig`):

- `auth.backend` — 旧設計の名残。`enable_bearer` / `enable_cookie` に統一済み
- `auth.enable_rbac` — 未実装のまま削除
- `auth.require_email_verification` — 未実装のまま削除
- `auth.google_enable`, `auth.google_allow_signup`,
  `auth.google_allow_signup_in_production`, and `auth.google_signup_role` —
  superseded by `GoogleSignupProfile`; the single mount they controlled is now
  exactly a profile at `f"{base_path}/google/id-token"` (or
  `fast_domain.testing.default_google_profile()` in tests). `AuthConfig` is a
  plain dataclass, so assigning a removed field still succeeds silently and no
  Google route is mounted; see the
  [Authentication Migration](./migration.md#removed-google-sign-in-fields) and the
  [Authentication Guide](./README.md#google-sign-in)

## Dependency Usage

- `get_current_active_user`
  - authenticated user required
- `get_current_user_with_role(...)`
  - role-based enforcement
- `require_admin`
  - admin-only fast-domain routes
  - already a dependency function: use `Depends(require_admin)`, not `Depends(require_admin())`
- `get_optional_user`
  - optional auth flows on the default mount
  - returns `None` for anonymous, invalid-token, and inactive-user requests
- `get_optional_user_any_mount`
  - request-based optional auth across every configured mount; media delivery (`assets/api/media.py`) uses this
  - returns `None` for anonymous, invalid-token, and inactive-user requests
- `require_any_role(...)`
  - explicit role allowlist on the default mount; admin allowed implicitly unless `include_admin=False`
- `get_optional_user_for(tenant)`
  - tenant-scoped counterpart of `get_optional_user`
- `require_tenant(tenant)`
  - `tenant` の auth mount 経由で認証された active ユーザーを要求する。HTTP 経由では他テナントの token は audience 検証か tenant 限定の user 検索で弾かれ、client には `401` が返る。`403 TENANT_MISMATCH` は user を直接渡して呼んだ場合の backstop
- `require_tenant_role(tenant, *roles, include_admin=False)`
  - `require_tenant(tenant)` に `require_any_role` 相当のロール許可リストを合成する。tenant surface には admin がいないため `include_admin` は既定で `False`

## Router Notes

- `create_auth_router()` calls `configure_auth()` during router creation
- `create_auth_test_client()` also refreshes auth configuration for test-specific config
- route factories (`create_login_router`, `create_csrf_router`,
  `create_register_router`, `create_google_router`) take an `AuthMount` and
  read mount-specific settings (tenant, cookie names, user manager) from it
  instead of reading global config inside handlers; `create_profile_router`
  takes the mount's `current_active_user` dependency directly
- `create_auth_router()` builds the default mount at `auth.base_path`, then
  builds login/logout/CSRF/profile/register (when allowed) for each
  `config.auth.tenant_mounts` entry under its own `base_path`; `create_admin_router()`
  is included only on the default mount
- Bearer and Cookie backends are both supported
- `GET {base_path}/csrf` (`create_csrf_router`) re-issues a CSRF token for a cookie-authenticated user and returns `400` for a Bearer-only request
- `CookieCSRFMiddleware` (installed by `configure_middleware()` when `auth.enable=True`) is gated by `auth.csrf_enabled`; it resolves the mount from the request path, and falls back to every mount whose auth cookie is present when the path or that mount's cookie does not pin one
- FastAPI Users standard `/auth/users/*` is not the main admin management API in fast-domain
- `GET /auth/admin/users` supports `limit` (default 100, max 1000), `offset` (default 0), and an optional `tenant` filter (omitted returns every tenant)
- `POST /auth/admin/users` requires `tenant` (422 if omitted) and resolves a user manager bound to that tenant via `get_user_manager_for(tenant)`
- `PATCH /auth/admin/users/{user_id}` does not accept `tenant` (`AdminUserUpdate` uses `extra="forbid"`); sending it is a 422
- `GET /.well-known/jwks.json` is registered only when auth uses an RS* algorithm and `auth.public_key` is configured
- Login rate limiting is enforced in `POST /auth/login` when `auth.login_rate_limit_enabled=True`.
- Each login attempt is reserved before password verification: the email, IP, email+IP, and device counters are incremented atomically first, and a bucket blocks when its new count exceeds its limit, so at most `limit` concurrent attempts per bucket reach password verification in a window.
- A rejected request gives its increments back, so it neither inflates the counters nor extends the lockout beyond the fixed window of the counter that blocked it.
- An admitted attempt stays counted as a failed credential attempt unless the login succeeds or a Google provider outage (`503`) returns it with `release_login_attempt`.
- The email and email+IP counters are per tenant (`build_login_rate_limit_subject` hashes the mount's tenant into the key). The IP counter is shared across mounts and with Google sign-in, which uses `build_ip_login_rate_limit_subject`.
- If the request has no client host, only the email counter is updated; IP and email+IP counters are skipped.
- Successful login clears the email+IP counter and releases its own reservation from the email, IP, and device counters; failures recorded earlier stay counted there.
- `auth.rate_limit_store="memory"` is process-local and intended for tests/local development.
  It sweeps expired entries on writes and caps retained counters to avoid unbounded process memory growth.
- Production startup logs a warning when login rate limiting is enabled with the process-local memory store.
- `auth.rate_limit_store="redis"` requires `auth.rate_limit_redis_url` and is the shared-store option for production.
  Redis increments set the fixed-window TTL atomically with the counter creation path, and releases run in a script that never takes a counter below zero.

## JWT Ops Notes

- `auth.status` and `auth.doctor` must not print `private_key`, `secret_key`, or PEM body contents.
- `auth.generate-rs256-keypair` defaults to `<config.data_path>/secrets/auth`.
- Without `--key-id`, `auth.generate-rs256-keypair` chooses a project/env/month based key id.
- Without `--issuer` / `--audience`, `auth.generate-rs256-keypair` emits project-name based issuer / audience settings.
- The key generation task prints a compact path-based `config_hook.py` helper plus guarded `hook_config` call snippet, and never prints PEM body contents.
- `auth.status` displays the recommended algorithm, key directory, default key id, issuer, and audience.
- `auth.doctor` should treat HS256 as backward-compatible but not preferred for external verification.
- `auth.doctor` reports `fail` (in every environment, not only production) when an HS* algorithm has no `secret_key` or uses the built-in default secret.
- `auth.doctor` should emit a generation hint for HS256 and when RS256 key material is missing.
- `auth.doctor` colorizes diagnostic level labels on interactive terminals, supports forced color with `FORCE_COLOR=1` / `CLICOLOR_FORCE=1`, and supports plain output with `--no-color` or `NO_COLOR`.
- Generated keys are intentionally outside `uploads/`.
- A complete existing key pair reprints the helper without overwriting; partial existing key files require `--force` or another `--key-id`.
- Key generation is an explicit operator action only. It must not run during app startup or config loading.
- fast-domain tasks must remain generic. Project-specific expected issuer / audience values are passed as CLI arguments or handled by downstream project docs.
- Online JWKS checks require `auth.doctor --base-url ...`; offline checks should not require a running API server.

## Schema Notes

- `UserProfileFields`, `UserIdentityProfile`, and `RoleManagedUserResponse` are internal base schemas used to keep public response fields consistent.
- `RoleManagedUserResponse` carries `tenant`, so `MeResponse` and `ManagedUserRead` both expose it.
- `MeResponse` and `ManagedUserRead` share the same role-managed public fields.
- `ProfileResponse` uses the identity/profile subset and intentionally omits `role` and `is_active`.
- `UserCreate` is the FastAPI Users manager input schema, used by the register and admin routes. The primary fast-domain admin/profile APIs use managed/public schemas instead.
- `RateLimitErrorResponse` documents the login `429` body with `detail` and `retry_after`.

## Tests That Cover Current Auth Behavior

- `tests/unit_tests/test_auth_models.py`
- `tests/unit_tests/test_auth_normalization.py`
- `tests/unit_tests/test_auth_schemas.py`
- `tests/unit_tests/test_auth_rate_limit.py`
- `tests/unit_tests/test_auth_backend.py`
- `tests/unit_tests/test_auth_config.py`
- `tests/unit_tests/test_auth_validation.py`
- `tests/unit_tests/test_auth_dependencies.py`
- `tests/unit_tests/test_auth_manager.py`
- `tests/unit_tests/test_auth_jwt.py`
- `tests/unit_tests/test_auth_google.py`
- `tests/unit_tests/test_auth_ops.py`
- `tests/integration_tests/test_auth_login.py`
- `tests/integration_tests/test_auth_admin_api.py`
- `tests/integration_tests/test_auth_tenant_isolation.py`
- `tests/integration_tests/test_google_id_token.py`
- `tests/integration_tests/test_google_code_exchange.py`
- `tests/integration_tests/test_google_profiles.py`
- `tests/integration_tests/test_cookie_auth.py`
- `tests/integration_tests/test_optional_auth.py`
- `tests/integration_tests/test_create_admin_command.py`
- `tests/integration_tests/test_user_passwd_command.py`
- `tests/integration_tests/test_auth_tenant_mounts.py`
- `tests/integration_tests/test_auth_role_dependencies.py`
- `tests/integration_tests/test_cookie_csrf.py`
- `tests/integration_tests/test_streaming_auth.py`
- `tests/integration_tests/test_auth_client_factory_async.py`

## Current Profile Fields

- `display_name`: required, max 100
- `avatar_url`: optional, max 500
- `bio`: optional self-introduction, max 1000

Main verified behaviors:

1. public registration creates a general user role
2. public registration cannot escalate to admin by passing `role`
3. role-based admin endpoints return `401/403/success` as expected
4. profile update works independently from admin management
5. Bearer and Cookie auth continue to work together
6. configurable JWT claims support issuer, audience, iat, and optional role
7. RS256 tokens validate with public key and publish public key data through JWKS
8. invalid, wrong-audience, and expired tokens are rejected before user lookup
9. auth JWT ops tasks expose safe status, diagnostics, and explicit RS256 key generation
10. login rate limiting returns `429` with `Retry-After` after configured failed credential attempts
11. successful login clears the email+IP rate limit counter and releases its reservation without clearing broader counters
12. a valid password-login device cookie skips only the email bucket while its per-device limit remains available

## Access Token Contract Notes

- `/auth/login` response includes `access_token`, `token_type`, `expires_in`,
  and `expires_at`.
- `expires_at` mirrors the JWT `exp` instant.
- `expires_in` is calculated from JWT `exp` at response creation time and is
  suitable for client cookie/storage TTLs.
- `User.role` in the database remains the authorization source.
- `role` claim is optional and intended for UI optimization only.
- Local JWT validation cannot detect logout, revocation, inactive users, deleted users, or role changes after token issuance.
- `/auth/me` remains the server-side source for current auth state and profile data.
- HS256 is backward-compatible and acceptable for simple single-service setups, but requires sharing a symmetric secret with any trusted verifier.
- RS256 + JWKS is recommended for new production deployments where another service, BFF, gateway, worker, or external runtime verifies access tokens.

## Login Rate Limit Contract Notes

- The contract is enabled by default (`auth.login_rate_limit_enabled=True`); set it to `False` to opt out.
- Blocked login returns HTTP `429`.
- `Retry-After` header and JSON `retry_after` body field use the same seconds value.
- Response `detail` is generic and must not reveal whether an email exists.
- Malformed login requests remain validation errors and are not counted as credential failures.
- Client IP comes from `request.client.host` unless `auth.login_rate_limit_trust_forwarded_for=True`.
- With `fast_domain.run` / `invoke server`, uvicorn resolves `request.client.host` from `X-Forwarded-For` only for peers in `FORWARDED_ALLOW_IPS` (or `config.uvicorn_forwarded_allow_ips`; default `127.0.0.1`), using the right-most untrusted address; CIDR ranges are accepted.
- Behind a loopback BFF or reverse proxy, keep `auth.login_rate_limit_trust_forwarded_for=False` and add `::1` to `FORWARDED_ALLOW_IPS` when the proxy may connect over IPv6.
- `auth.login_rate_limit_trust_forwarded_for=True` trusts the first `X-Forwarded-For` value from every peer and bypasses uvicorn's peer check; use it only on servers that do not resolve proxy headers themselves, behind a proxy that replaces the header.
- Successful password login issues a tenant-scoped, signed device cookie by default; it is independent of Cookie auth and can be disabled with `auth.login_device_cookie_enabled=False`.
- The cookie exempts only its matching tenant and normalized email from the email bucket while `auth.login_rate_limit_max_failed_by_device` is below its limit; IP, email+IP, and device counters still apply.
- The cookie never authenticates users and survives logout-all and password reset; Bearer-only clients that do not retain it receive no exemption.

## Feature Declaration

auth feature declaration:

- router: `fast_domain.auth.api`
- task package: `fast_domain.auth.tasks`
- model location: `fast_domain.auth`

With `config.auth.enable = True`, the auth router and `auth.create-admin` task are resolved through feature declaration.

## Related Documents

- [Authentication Guide](./README.md)
- [Default User Creation](./default_user_creation.md)
- [Testing Guide](../testing/README.md)
