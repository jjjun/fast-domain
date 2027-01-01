# Authentication Guide

`fast_domain.auth` provides FastAPI Users based authentication with Bearer and Cookie backends.

## Main Components

- config: `src/fast_domain/auth/config.py` (dataclass), `mounts.py`
  (`TenantMount`, `GoogleSignupProfile`, mount resolution), `validation.py`
  (structured production-safety checks)
- backend: `src/fast_domain/auth/backend.py` (per-mount registry, JWT strategy
  cache, cookie helpers, session issuance after sign-in)
- dependencies: `src/fast_domain/auth/dependencies.py`; role hierarchy in
  `roles.py`, capability persistence in `capabilities.py`
- manager and user database: `src/fast_domain/auth/manager.py`
- API: `src/fast_domain/auth/api/routes/`; Google identity resolution and
  provisioning in `google_signin.py`, token verification in `google.py`
- models: `src/fast_domain/auth/models.py`
- login rate limiting: `rate_limit.py` and `rate_limit_store.py`
- CSRF: `csrf.py` and `middleware.py`
- signing and verifying the CSRF token and the login-device token:
  `_signed_token.py` (internal)
- stream-safe auth: `streaming.py`
- operator tooling: `ops/` package, `scripts/`, `tasks/auth.py`

## Core Endpoints

Default base path:

```text
/auth
```

Main endpoints:

- `POST /auth/login` (mounted unless `config.auth.allow_password_login=False`)
- `POST /auth/logout`
- `POST /auth/logout-all` (authenticated; revokes all access tokens for the user)
- `GET /auth/csrf` (cookie authentication only; see
  [CSRF Protection](#csrf-protection-for-cookie-authentication))
- `POST /auth/register` (mounted only when
  `config.auth.allow_user_registration=True`; default: `False`)
- `GET /auth/me`
- `PATCH /auth/profile`
- `POST /auth/admin/users`
- `GET /auth/admin/users`
- `PATCH /auth/admin/users/{user_id}`
- `DELETE /auth/admin/users/{user_id}`
- `PUT /auth/admin/users/{user_id}/capabilities/{name}`
- `DELETE /auth/admin/users/{user_id}/capabilities/{name}`
- `DELETE /auth/me` (mounted only when
  `config.auth.allow_self_deletion=True`)

`POST /auth/logout` only clears the caller's auth and CSRF cookies. It does not
revoke the access token. `POST /auth/logout-all` requires authentication,
rotates the user's `token_version`, and revokes every outstanding token for
that user across all devices, including the token used to call it.

`POST /auth/login` takes a form body with `username` (the email address) and
`password`. The route code and the checks in front of it produce these failure
responses:

- `400 LOGIN_BAD_CREDENTIALS` for an unknown email, a wrong password, an
  inactive account, or a stored password hash in an unsupported format. The
  response does not say which of these applied.
- `403` with the detail `CSRF origin validation failed` when the origin check
  on login rejects the request. When the request already carries an auth
  cookie, the full CSRF flow applies as well: `403` with
  `CSRF origin validation failed` without a trusted `Origin` or `Referer`, or
  `403` with `CSRF token validation failed` without a valid `X-CSRF-Token`. See
  [CSRF Protection](#csrf-protection-for-cookie-authentication).
- `429` with a `Retry-After` header when a login rate limit is reached. See
  [Login Rate Limit Contract](#login-rate-limit-contract).
- `422` for a malformed form body.
- `404` when the mount sets `allow_password_login=False`, because the route is
  not mounted. See [Password Login Opt-Out](#password-login-opt-out).

Every auth route that reads a request body accepts at most 64 KiB, whatever the
content type, and returns `413` with the plain text `Request body too large` for
a larger one. The check runs before the body is parsed, so before authentication
and the rate limits. A lower `config.files.max_request_body_bytes` also lowers
this cap. See [Files Guide: Size Limits](../files/README.md#size-limits).

`GET /auth/admin/users` accepts `limit` (default 100, max 1000), `offset`
(default 0), the optional `tenant` filter described under
[Tenants](#tenants). `DELETE /auth/admin/users/{user_id}` returns `204` with no
body, `404 USER_NOT_FOUND` for an unknown id, and
`400 ADMIN_SELF_DELETE_NOT_ALLOWED` when an admin deletes their own account.
The admin delete returns `409 USER_DELETE_BLOCKED_BY_REFERENCES` when a
downstream row still references the user, and `409 USER_DELETION_VETOED` when a
deletion hook refuses the request.

The capability routes set or remove a lowercase slug capability for one user.
The `PUT` body is `{"value": true}` or `{"value": false}` and returns the
stored name and value. Both `PUT` and `DELETE` accept an optional `tenant`
query parameter: an invalid tenant returns `400 INVALID_TENANT`, an unknown
user returns `404 USER_NOT_FOUND`, and a tenant that does not match the user's
tenant returns `409 CAPABILITY_TENANT_MISMATCH`. Repeated `PUT` requests update
the same row; repeated `DELETE` requests return `204`. `DELETE` without a
`tenant` remains idempotent and returns `204` for any user id. Add
`capability=<name>` to `GET /auth/admin/users` to return only users whose value
for that capability is true.

A capability name is a lowercase slug of 1 to 64 characters from `a-z`, `0-9`,
`_`, and `-`. `PUT` and `DELETE` return `400 INVALID_CAPABILITY_NAME` for any
other `{name}`, before they look up the user. The `capability` filter of
`GET /auth/admin/users` returns `400 INVALID_CAPABILITY_NAME` in the same way,
except that an empty value or a value longer than 64 characters fails query
validation with `422`.

### Account Deletion

Both admin deletion and opt-in self-service deletion run the configured user
deletion hooks before removing the auth user. Hooks share the deletion
transaction: if one raises, all changes are rolled back. A hook can raise
`UserDeletionVetoed(reason)` from `fast_domain.auth.deletion` to refuse the
deletion with `409 USER_DELETION_VETOED`.

Configure hooks as `module:function` import paths. Async hooks receive an
`AsyncSession`; synchronous hooks run through `AsyncSession.run_sync` and
receive a synchronous `Session` on the same connection and transaction. Hooks
run in registration order. Import failures or non-callable entries fail auth
router setup.

```python
config.auth.user_deletion_hooks = [
    "myapp.account_deletion:delete_user_data",
]
```

Applications can also register a callable programmatically with
`register_user_deletion_hook` from `fast_domain.auth.deletion`.

Self-service deletion is opt-in. Set `config.auth.allow_self_deletion=True` for
the default mount or `TenantMount.allow_self_deletion=True` for an additional
mount. The route is `DELETE {base_path}/me`, returns `204`, and clears that
mount's auth, CSRF, and login-device cookies. Cookie-authenticated requests
remain subject to the normal CSRF requirement. Users with an admin-equivalent
role receive `400 ADMIN_SELF_DELETE_NOT_ALLOWED`; use the platform admin API
to delete other accounts. Successful deletions are logged at INFO with user
id, tenant, and actor id, without email addresses.

Self-service deletion hard-deletes the account. It does not deactivate the
account for a retention period or schedule a later purge.

The route also requires a recently issued access token. The request must
present a bearer or cookie token for that mount that passes normal token
validation, belongs to the authenticated user, and carries an `iat` claim no
older than `self_deletion_max_token_age_seconds`. The setting defaults to `600`
(10 minutes) on `config.auth` for the default mount, and
`TenantMount.self_deletion_max_token_age_seconds` overrides it per mount
(`None` inherits the `config.auth` value). Otherwise the route responds
`403 REAUTHENTICATION_REQUIRED` before any deletion hook runs, without writing
to the database or clearing cookies. A token without an `iat` claim never
qualifies, so `config.auth.access_token_include_iat` must stay `True` on every
mount that enables self-deletion. Startup validation rejects
`allow_self_deletion=True` with `access_token_include_iat=False`, and rejects a
non-positive `self_deletion_max_token_age_seconds`.

The client flow on `403 REAUTHENTICATION_REQUIRED` is to have the user sign in
again, with a password or Google, and retry `DELETE {base_path}/me` with the
new token within the window. Both sign-in paths issue a token with a fresh
`iat`. A long `access_token_expire_minutes` does not widen the window: the
token's age is measured from `iat`, not from its expiry.

Profile fields currently exposed by user responses:

- `display_name`: required public display name, 1 to 100 characters
- `avatar_url`: optional profile image URL, max 500 characters
- `bio`: optional public self-introduction, max 1000 characters

`GET /auth/me` and the admin user responses additionally return `id`, `email`,
`tenant` (the tenant the account belongs to), `role`, and `is_active`.
`PATCH /auth/profile` responds with `id`, `email`, and the three profile fields
only; it does not include `tenant`, `role`, or `is_active`.

## Authorization Policy

Authentication uses FastAPI Users.

Authorization uses fast-domain's `role` field.

Current policy:

- public registration creates a general user role
- admin-only business endpoints are protected with `Depends(require_admin)` / `get_current_user_with_role(...)`
- `is_superuser` remains on the user model for compatibility, but new fast-domain authorization logic should not depend on it

Arbitrary role strings are supported. `normalize_role()` strips surrounding
whitespace, truncates roles to 50 characters, and does not validate them against
`UserRole`. Role comparison remains case-sensitive.

`normalize_role()` and `normalize_tenant()` reject a value containing a
control character or a zero-width/format character (Unicode category `Cc` or
`Cf`, e.g. a NUL byte or U+200B ZERO WIDTH SPACE) with a `ValueError`
(surfaced as `400`). These characters survive `str.strip()` and previously
could reach storage embedded in an otherwise exact-match role or tenant,
stepping around the admin-equivalence gate below (fast-domain#388).

`normalize_display_name()`, `normalize_bio()`, and `normalize_avatar_url()`
reject only a control character (`Cc`, e.g. a NUL byte), also as a
`ValueError` surfaced as `400`. These free-text fields are never compared for
authorization, so unlike `role`/`tenant` they still accept `Cf` characters
such as U+200D ZERO WIDTH JOINER, which is used throughout multi-person and
profession emoji sequences.

Threshold dependencies only recognize roles in the built-in role hierarchy. A
role absent from that hierarchy satisfies neither `require_admin` nor
`get_current_user_with_role(...)`, including a threshold request for the same
arbitrary role. Use `require_any_role(...)` to make a narrow role useful on
explicitly selected endpoints without changing threshold semantics.

### Tenants

Identity is `(tenant, email)`, not email alone. The same email may exist once
per tenant as fully independent accounts with independent passwords and
lifecycle. An account belongs to exactly one tenant and never moves between
tenants.

`config.auth.tenant` (default `"default"`) names the tenant served by the
existing global auth mount at `auth.base_path`. Public register (when enabled), login,
`/auth/me`, Google signup profiles mounted on this tenant, and the default
`get_user_manager` / `get_user_db` dependencies all resolve users inside
`config.auth.tenant`.

Additional tenants are served by their own auth mounts, configured with
`config.auth.tenant_mounts`: each mount validates only its own JWT audience,
uses its own cookie names, and can coexist with other mounts on one host. See
the [Tenants guide](./tenants.md) for `TenantMount` configuration, the
`require_tenant` / `require_tenant_role` dependencies, host versus
path-prefix deployment, Google sign-in per tenant, and a two-mount testing
recipe.

The admin API is a platform API rather than a tenant API:

- `POST /auth/admin/users` requires `tenant` (no default; omitting it is a
  `422`) and creates the account in that tenant, resolving a user manager
  bound to it via `get_user_manager_for(tenant)` so the `(tenant, email)`
  uniqueness check and the admin-password guard apply inside that tenant. A
  duplicate `(tenant, email)` returns `400 USER_ALREADY_EXISTS`.
- Accounts created by `POST /auth/admin/users` start with `is_verified=False`:
  an admin cannot prove that the end user owns the email. The account's first
  Google sign-in therefore reclaims it (see [Google Sign-In](#google-sign-in)),
  and the password the admin set stops working. For an account meant for Google
  sign-in, have its owner sign in with Google instead of the initial password;
  restore password login afterwards with `reset_user_password()` if it is still
  needed.
- `PATCH /auth/admin/users/{user_id}` rejects every field that its request
  schema `AdminUserUpdate` does not define with a `422`. It therefore does not
  accept `tenant`. Tenant is immutable on an account — moving an account
  between tenants means creating a new account in the target tenant.
- `GET /auth/admin/users` accepts an optional `tenant` query filter; omitted
  returns users from every tenant.
- `role` remains privilege *within* a tenant. `admin` is a platform-level role
  held only by accounts in the default (operator) tenant; tenants do not have
  their own admins.
- Admin-equivalent roles (`role` equal to `config.auth.default_admin_role`, or
  the literal `"admin"` role) are rejected outside `config.auth.tenant`:
  `POST /auth/admin/users`, `PATCH /auth/admin/users/{user_id}` changing
  `role`, public registration, and `create_admin_user()` /
  `auth.create-admin --tenant ...` all raise or return `400
  ADMIN_ROLE_REQUIRES_DEFAULT_TENANT` for a non-default tenant.

`fast_domain.auth.manager.get_user_db_for(tenant)` /
`get_user_manager_for(tenant)` return FastAPI dependencies bound to an
explicit tenant; `get_user_db` / `get_user_manager` remain the default-tenant
instances used by every existing `Depends(get_user_manager)` call site.
`UserManager.create()` resolves the tenant from that binding rather than from
the `UserCreate` payload: an omitted `UserCreate.tenant` defaults to the bound
tenant, and a caller-supplied `UserCreate.tenant` that disagrees with the
binding raises `ValueError("CREATE_TENANT_MISMATCH")` instead of silently
writing into the wrong tenant. This is a distinct code from the `403
TENANT_MISMATCH` that `require_tenant` / `resolve_stream_auth_user` keep as a
backstop for an authenticated principal on the wrong mount (see below):
`CREATE_TENANT_MISMATCH` is a `400` describing a create payload that disagrees
with the manager it was handed to, not an authorization outcome.

After changing a tenant name in configuration, rename existing rows with
`uv run invoke auth.rename-tenant --from OLD --to NEW`. The task
is a dry run by default and prints counts for `auth_users` and
`auth_oauth_accounts`. Add `--execute` to apply both updates in one transaction;
it checks both tenant-scoped unique constraints before changing either table.

Email is stored and compared lowercased. `normalize_email()` strips and
lowercases on every write path (registration, admin create, Google
provisioning, `create_admin_user()`, `reset_user_password()`), and
`(tenant, email)` uniqueness applies to that stored, lowercased value:
registering `Foo@Example.com` stores `foo@example.com`, and either spelling
logs in to the same account.

## Public Register And Admin Create

`POST /auth/register` is the public self-registration endpoint when
`config.auth.allow_user_registration=True`.

- it is for general users only
- client-provided role escalation is not part of the public contract
- the created role is normalized to `config.auth.default_user_role`

Admin-managed user creation is separate:

- `POST /auth/admin/users`
- admin only
- accepts explicit role selection for managed users

## Password Login Opt-Out

`config.auth.allow_password_login` (default `True`) and
`TenantMount.allow_password_login` decide per mount whether `POST {base_path}/login`
is mounted. Set it to `False` on a Google-only mount, whose accounts hold random
passwords nobody knows: the route then returns `404` before any rate-limit check
or password hashing, so it cannot be used to make the server hash passwords.
`/logout`, `/logout-all`, `GET /csrf`, the profile routes, and the Google routes
stay mounted, because Google-issued tokens still need them. The bearer
`tokenUrl` in OpenAPI still names `{base_path}/login`; it is documentation only.

Startup validation rejects a mount that sets `allow_password_login=False`
together with `allow_user_registration=True`, in every environment, since
registered accounts could not log in.

## Password Hashing

fast-domain uses Argon2id for all new passwords, including public registration,
admin creation, and password resets. Its parameters are 3 iterations, 64 MiB
of memory, 4 parallel threads, a 32-byte hash, and a 16-byte random salt.

`config.auth.password_hash_scheme` was removed. Bcrypt hashes are not accepted;
reset affected passwords before upgrading to this version.

Argon2id is CPU and memory heavy, so request paths hash off the event loop.
`UserManager.authenticate` (password login), `UserManager.create` (public
registration and admin user creation), and the Google sign-in provisioning and
reclaim paths call `hash_password_async` and
`verify_and_update_password_async` from `fast_domain.auth.manager`, which run the
work through `asyncio.to_thread`. At most `PASSWORD_HASH_CONCURRENCY` (4) hashes
run at once per event loop, because each uses 64 MiB; further requests wait on a
semaphore without blocking other routes. There is no config key for this limit.
`UserManager.create` mirrors `BaseUserManager.create` so the hash can be awaited:
the password policy and the duplicate-email check still run before the hash, so a
request rejected by either costs no Argon2id hash.

No route changes a password through `UserManager.update` or `_update`: the profile
and admin `PATCH` routes accept no password field, and fast-domain mounts no
reset-password route. `_update` therefore still hashes inside fastapi-users and is
not on a request path; a route that adds password changes must hash through
`hash_password_async`. Scripts, invoke tasks, and `fast_domain.testing` hash
synchronously.

## Bearer And Cookie

The auth backend can enable Bearer, Cookie, or both.

Example:

```python
def hook_config(config):
    config.auth.enable = True
    config.auth.enable_bearer = True
    config.auth.enable_cookie = True
    return config
```

Relevant settings:

- `config.auth.enable_bearer`
- `config.auth.enable_cookie`
- `config.auth.cookie_name`
- `config.auth.cookie_secure`
- `config.auth.cookie_httponly`
- `config.auth.cookie_samesite`

## CSRF Protection For Cookie Authentication

Unsafe requests are subject to this browser CSRF flow whenever the auth cookie is
present, requiring a trusted `Origin` or `Referer` and a signed double-submit
`X-CSRF-Token`; requests with no auth cookie are exempt from it. A request that
fails the flow gets `403` with the detail `CSRF origin validation failed` or
`CSRF token validation failed`. The `Authorization` header has no bearing on
this decision, so a client holding both an auth cookie and a bearer token must
still send the CSRF token.

Password and Google login endpoints also validate the browser origin before
authentication when cookie auth and CSRF protection are enabled, whether or not
the request carries an auth cookie. A present `Origin` or `Referer` must be
trusted; `Sec-Fetch-Site: cross-site` is rejected when the origin is absent or
untrusted. Requests with no `Origin`, `Referer`, or cross-site fetch signal
remain available to non-browser clients. A rejected request gets `403` with the
detail `CSRF origin validation failed`. This check runs before password or
Google identity verification and does not record a failed login. The check is
attached to the password and Google sign-in route factories, so routes mounted
under custom prefixes or paths stay protected. Configured tenant login mounts
use the same route factories.

The login response includes `csrf_token` and the same token in the
`X-CSRF-Token` response header. Send it in that header for the next unsafe
request. Each unsafe cookie request that passes the CSRF check returns a
replacement token in the response header, including when the endpoint responds
with a `4xx`, and updates the `csrf_token` cookie. The cookie is host-only, so a
page on another origin cannot read it; a cross-origin client can bootstrap or
refresh its token with `GET /auth/csrf` while authenticated by cookie. A
`GET /auth/csrf` request that is authenticated by a bearer token and carries no
auth cookie gets `400`. Cookie logout also requires a token, but does not
return a replacement because it clears the auth cookie. When cookie auth is
enabled, `configure_middleware()` exposes `X-CSRF-Token` to credentialed
cross-origin clients.

Configure browser origins explicitly. An empty list permits only the API's own
origin, which is safe for same-origin applications but does not authorize a
sibling subdomain.

```python
def hook_config(config):
    config.auth.csrf_trusted_origins = ["https://app.example.com"]
    config.auth.csrf_token_ttl_seconds = 900
    return config
```

`csrf_trust_forwarded_origin` is off by default. Enable it only behind a
trusted reverse proxy that removes client-supplied `Forwarded`,
`X-Forwarded-Proto`, and `X-Forwarded-Host` headers before adding its own.
In production, the security check warns when this option is enabled. The proxy
must replace these headers, not append client-supplied values.

`config.auth.csrf_enabled` (default `True`) controls two checks. Setting it to
`False` stops `CookieCSRFMiddleware` from requiring a trusted origin and token
on unsafe cookie requests, and it also turns off the origin check on the
password and Google login endpoints (`validate_cookie_login_origin` in
`fast_domain.auth.csrf`). Login and `GET /auth/csrf` still return tokens. Leave
it on for any deployment that accepts auth cookies from browsers.
Production startup rejects `csrf_enabled=False` when cookie authentication is
enabled.

`CookieCSRFMiddleware` runs before dependency resolution, so it cannot know
which mount will authenticate the request. It first resolves the mount from the
request path and uses that mount's cookie when the request carries it. When the
path matches no mount, or the matched mount's cookie is absent, it considers
every mount whose auth cookie is present, and the request passes if the
`X-CSRF-Token` header validates against any one of them (the token must match
that mount's CSRF cookie and be bound to that mount's auth cookie). The
replacement token and `csrf_token` cookie are issued for the mount that matched.
`create_app()` installs the middleware whenever `config.auth.enable=True`.

## Access Token Contract

`/auth/login` returns a JWT access token. Bearer and Cookie auth use the same
token strategy.

Successful login responses include token expiration metadata:

- `access_token`: JWT access token
- `token_type`: always `bearer`
- `expires_in`: remaining lifetime in seconds at response creation time
- `expires_at`: UTC timestamp matching the JWT `exp` claim

`exp` remains the source of truth. `expires_at` is derived from that claim, and
clients should treat it as the same instant. `expires_in` is derived from
`exp - response_time` and is intended for client storage TTLs such as HTTPOnly
cookie `Max-Age`.

Default token claims:

- `sub`: user id
- `aud`: token audience, default `["fastapi-users:auth"]`
- `exp`: expiration time
- `iat`: issued-at time, enabled by default
- `token_version`: opaque per-row marker, always included (not configurable).
  Unlike `role` below, this is a security check, not a display hint: a hard
  delete removes the `User` row outright, so any account created afterward --
  whether or not it reuses the deleted row's id -- gets a fresh random value,
  and `read_token()` rejects a token whose `token_version` no longer matches
  the current row. Logout-all and operator password resets rotate this marker.
  Applying migration `z1b3d5f7a9c2` (issue #387), which
  backfills this column, invalidates every access token issued before the
  upgrade -- all logged-in users are signed out and must log in again.

Project-level validation claims can be configured:

```python
def hook_config(config):
    config.auth.enable = True
    config.auth.secret_key = os.environ["FAST_DOMAIN_AUTH_SECRET_KEY"]
    config.auth.access_token_issuer = "mine-api"
    config.auth.access_token_audience = "mine-dashboard"
    config.auth.access_token_include_iat = True
    config.auth.access_token_include_role = False
    return config
```

`config.auth.access_token_include_role=True` adds the user's current `role` to
newly issued tokens. This claim is for UI branching or early rendering hints
only. Authorization remains based on the database `User.role`; a role claim can
stay stale until the token expires.

Local JWT validation can reject malformed, expired, wrong-audience, or
wrong-issuer tokens without calling the API. It cannot detect logout-all,
password resets, inactive users, or role changes after token issuance. Use
`/auth/me` when the client needs the current server-side auth state.

Server-side validation (any request that reaches `read_token()`, including
`/auth/me`) detects account deletion, logout-all, and password resets: the
`token_version` claim check above fails closed once the row is deleted or its
version is rotated, independent of `exp`. `read_token()` verifies the
signature, the expiry, the audience, and a configured issuer before it looks
up the user, so a malformed, expired, wrong-audience, or wrong-issuer token is
rejected without a user lookup.

## Login Rate Limit Contract

Login rate limiting is enabled by default. Configure the store and limits at
the project level; use Redis for production deployments:

```python
def hook_config(config):
    config.auth.login_rate_limit_enabled = True
    config.auth.rate_limit_store = "redis"
    config.auth.rate_limit_redis_url = os.environ["AUTH_RATE_LIMIT_REDIS_URL"]
    config.auth.login_rate_limit_window_seconds = 300
    config.auth.login_rate_limit_max_failed_by_email = 10
    config.auth.login_rate_limit_max_failed_by_ip = 50
    config.auth.login_rate_limit_max_failed_by_email_ip = 5
    config.auth.login_rate_limit_max_failed_by_device = 5
    config.auth.login_device_cookie_enabled = True
    config.auth.login_device_cookie_max_age_seconds = 2592000
    return config
```

Configured limits use fixed-window counters for failed credential attempts:

- email
- client IP
- email + client IP
- device cookie

The email and email + IP counters are scoped per tenant: the tenant of the mount
being logged in to is part of the hashed key, so the same email failing on two
mounts does not share a counter. The client IP counter is not tenant-scoped. It
is shared by every mount's password login and by Google sign-in (see below), so
failures against one mount count toward the IP limit on all of them.

The client IP and email + IP counters identify an IPv4 client by its address and
an IPv6 client by its /64 network, because one IPv6 subscriber normally controls
a whole /64 and can use a new address for every request. All clients in one /64
therefore share these counters, as clients behind one IPv4 NAT address do. An
IPv4-mapped IPv6 address (`::ffff:192.0.2.1`) counts as its IPv4 address, and a
zone id (`fe80::1%eth0`) is ignored. The prefix length is fixed. Log records keep
the full client address.

Each login attempt is reserved before password verification. Every configured
counter is incremented first, as one atomic step per counter, and the attempt
is blocked when any counter's new value exceeds its limit. Concurrent requests
therefore cannot all pass a check before the first failure is recorded: at most
`limit` attempts per counter reach password verification in a window, and the
rest receive `429` without being verified. Counters include attempts that are
still being verified, so a burst of more simultaneous logins than a limit from
one address, email, or device is cut off at that limit even if some of them
would have succeeded.

An admitted attempt stays counted as a failed credential attempt when
authentication rejects it. A request that raises before it finishes also keeps
its reservation, so an unexpected error counts as a failure rather than as a
free guess. Malformed login requests continue to use FastAPI validation and are
not counted as credential failures.

A blocked request gives back every increment it made, so rejected requests do
not add to the counters and cannot extend a lockout: each counter's fixed window
starts at its first counted attempt and ends `login_rate_limit_window_seconds`
later, whatever arrives in between. The `Retry-After` value is the longest
remaining window among the counters that blocked the request.

After a successful password login, fast-domain issues a signed device cookie by
default, regardless of `config.auth.enable_cookie`. The default cookie name is
`login_device_cookie`; `TenantMount.login_device_cookie_name` can override the
name for an additional mount, whose default is `{tenant}_login_device_cookie`.
The cookie is `HttpOnly`, uses `config.auth.cookie_secure` and
`config.auth.cookie_samesite`, is scoped to that mount's login route, and has a
30-day lifetime by default. `config.auth.login_device_cookie_enabled=True` by
default; setting it to `False` disables both issuance and use.
`config.auth.login_device_cookie_max_age_seconds` sets its lifetime.

The token contains its version, tenant, a hash of the tenant-scoped normalized
email used by the email bucket, a random nonce, and its issue time. It does not
contain the email or user ID. A valid token skips only that email bucket while
its device counter is below `config.auth.login_rate_limit_max_failed_by_device`
(default 5); IP, email+IP, and device limits still apply before password
verification. Attempts with a valid device cookie still count toward the email,
IP, and email+IP counters as well as the device's counter; only the email limit
is skipped. Once the device limit is
reached, its cookie no longer exempts the email bucket until the counter window
expires. A new device remains subject to the email bucket.

The device cookie only changes rate limiting; it never authenticates a request
or triggers a database lookup before password verification. It is not tied to
the user's token version, so logout-all and password reset do not revoke it.
Bearer-only clients that do not retain cookies receive no exemption. Google
sign-in remains IP-limited and does not use the device cookie.

When a limit is reached, `POST /auth/login` returns HTTP `429` with:

- `Retry-After` response header
- JSON body field `retry_after`, the same number of seconds as the header
- generic `detail` from `config.auth.login_rate_limit_detail`

The `detail` text is the same whichever limit was reached. Keep a custom
`login_rate_limit_detail` generic, so that the response does not say whether an
email address is registered.

Example:

```json
{
  "detail": "Too many login attempts. Please try again later.",
  "retry_after": 300
}
```

A successful login clears the narrow email+IP counter and returns its own
reservation to the email, IP, and device counters, so it does not consume an
attempt. Failures recorded earlier stay counted in those broader counters so one
successful attempt does not erase wider attack signals.

Stores:

- `memory`: process-local store for tests and local development
- `redis`: shared store for multi-process or production deployments

Both stores make each increment and each release atomic. A release never
creates or extends a window and never takes a counter below zero; a counter
that reaches zero is removed so the next attempt starts a new window.

Production deployments should use `redis` or another shared upstream control
because a process-local memory counter resets on restart and does not coordinate
between workers. When login rate limiting is enabled in production with the
memory store, fast-domain logs a startup warning. The memory store sweeps
expired counters on writes and caps retained counters to prevent unbounded
process growth, but it remains a local-development option rather than a
production coordination mechanism.

By default, rate limiting uses `request.client.host`. With `fast_domain.run` or
`uv run invoke server`, uvicorn has already resolved that value from its
trusted-proxy list `FORWARDED_ALLOW_IPS` (default `127.0.0.1`). It reads
`X-Forwarded-For` only when the connecting peer is in that list, picks the
right-most address that is not itself trusted, and accepts CIDR ranges. The
proxy may therefore append to the header, and a peer outside the list is keyed by
its own address whatever header it sends. See
[Production Guide](../production.md#client-ip-and-trusted-proxies) for the list
and the `config.uvicorn_forwarded_allow_ips` override.

Recommended setup for a BFF or reverse proxy on loopback: keep
`config.auth.login_rate_limit_trust_forwarded_for=False` and add `::1` to
`FORWARDED_ALLOW_IPS` (for example `127.0.0.1,::1`) when the proxy may connect
over IPv6, because the default list is IPv4 loopback only. Clients that call the
API directly, such as LAN services, are then keyed by their own peer address.

`config.auth.login_rate_limit_trust_forwarded_for=True` is only for servers that
do not resolve proxy headers themselves, such as a non-uvicorn ASGI server or
uvicorn with `proxy_headers=False`. It makes fast-domain use the first
`X-Forwarded-For` value from every peer that reaches the listener, which bypasses
uvicorn's peer check; any caller that reaches the listener without going through
the proxy can then choose its rate-limit address. The production security check
warns when this option is enabled. When the flag is required, the listener must
be reachable only through the proxy, and the proxy must replace
`X-Forwarded-For`, not append the client-supplied value; for example, nginx
`$proxy_add_x_forwarded_for` appends it.
If no client host is available, only the email counter is used for that request;
IP and email+IP counters are skipped instead of sharing a global unknown bucket.

### Named rate limiters

Use `get_rate_limiter()` for programmatic checks or
`rate_limit_dependency()` to protect a FastAPI route. Both use the shared
`config.auth.rate_limit_store` and `config.auth.rate_limit_redis_url` settings.
The limiter allows `limit` requests in a fixed window; each additional request
returns the remaining seconds until that window resets.

```python
from fastapi import APIRouter, Depends

from fast_domain.auth.rate_limit import get_rate_limiter, rate_limit_dependency

write_limiter = get_rate_limiter("user-write", limit=30, window_seconds=60)


async def update_user(user_id: int):
    retry_after = await write_limiter.consume(str(user_id))
    if retry_after is not None:
        ...


write_limit_dependency = rate_limit_dependency(
    "user-write-route",
    limit=30,
    window_seconds=60,
    key_fn=lambda request: str(request.state.user.id),
)

router = APIRouter()


@router.post("/users/{user_id}", dependencies=[Depends(write_limit_dependency)])
async def write_user(user_id: int):
    ...
```

To limit by client address, build the key with `client_rate_limit_key()`. It
applies the IPv6 rule of the login counters (see
[Login Rate Limit Contract](#login-rate-limit-contract)). `get_client_ip()`
returns the full address, so its value used directly as the key lets an IPv6
client avoid the limit by changing its address:

```python
from fastapi import Request

from fast_domain.auth.rate_limit import (
    client_rate_limit_key,
    get_client_ip,
    rate_limit_dependency,
)
from fast_domain.config import config


def client_key(request: Request) -> str:
    client_ip = get_client_ip(request, config.auth)
    return client_rate_limit_key(client_ip) if client_ip else "unknown-client"


contact_limit_dependency = rate_limit_dependency(
    "contact-form",
    limit=5,
    window_seconds=3600,
    key_fn=client_key,
)
```

Text that is not an IP address, such as a host name, is returned unchanged.

`consume_sync()` provides the same behavior for synchronous call sites. Each
limiter key is stored as `ratelimit:{name}:{sha256(key)}`, so the supplied key
is not stored in Redis. `rate_limit_dependency()` raises HTTP `429` with a
generic `RateLimitErrorResponse` body and a `Retry-After` header. `create_app()`
registers the response handler automatically; an application built directly
with `FastAPI` should call `register_rate_limit_exception_handler(app)`.

### Registration rate limit

Public registration is unlimited by default. Set
`config.auth.registration_rate_limit_enabled=True` to limit every mounted
`POST {base_path}/register` by client IP.
`config.auth.registration_rate_limit_limit` (default `5`) is the number of
registration requests one client IP may send in one window, and
`config.auth.registration_rate_limit_window_seconds` (default `3600`) is the
length of the window. Startup validation rejects a value of zero or less for
either setting while the limit is enabled. A request over the limit gets the
`429` response of `rate_limit_dependency()` described above. The client IP is
resolved as for login: `request.client.host` as resolved by uvicorn's
`FORWARDED_ALLOW_IPS`, unless `login_rate_limit_trust_forwarded_for` makes
fast-domain trust the first `X-Forwarded-For` value from every peer; leave that
flag off unless the server does not resolve proxy headers itself. IPv6 clients
are counted per /64 network, also as for login. Production startup warns when
registration is enabled without its rate limit.

The production security check reports
`registration rate limit is enabled for public registration` and fails when
any public registration mount lacks this limit. If no client address can be
resolved, registration requests share the `unknown-client` bucket and
fast-domain logs this condition once per process.

Registration and named limiters share the same store as login limiting. If
multiple projects use the same Redis database, configure a distinct Redis DB
index for each project to keep their counters isolated.

## Google Sign-In

Google Identity Services credentials can sign in existing users and, when a
signup profile allows it, create a user on first sign-in. Every mount is a
`GoogleSignupProfile` at an exact absolute path; it is not placed under
`auth.base_path`. Paths must be non-empty and unique.

```python
from fast_domain.auth.config import GoogleSignupProfile


def hook_config(config):
    config.auth.enable = True
    config.auth.google_client_id = os.environ["GOOGLE_CLIENT_ID"]
    config.auth.google_allowed_domains = ["example.com"]
    config.auth.google_require_nonce = True
    config.auth.google_require_pkce = True
    config.auth.google_jwks_url = "https://www.googleapis.com/oauth2/v3/certs"
    config.auth.google_jwks_cache_seconds = 3600
    config.auth.google_signup_profiles = [
        GoogleSignupProfile(
            path="/auth/google/id-token",
            allow_signup=True,
            signup_role="visitor",
            allow_signup_in_production=True,
        ),
    ]
    return config
```

The example above mounts at `auth.base_path + "/google/id-token"`, a common
choice for a single-tenant deployment's only Google mount; a multi-surface
deployment declares one profile per mount instead, optionally on different
tenants (see [Google Sign-In Per Tenant](./tenants.md#google-sign-in-per-tenant)).

The profile `client_id` overrides `google_client_id` for that mount. When it is
unset, the global client ID is used. `GoogleSignupProfile.require_nonce` and
`require_pkce` can override the corresponding global settings for one profile;
otherwise `google_require_nonce` and `google_require_pkce` apply. Shared domain,
JWKS, cookie, CSRF, JWT, and rate-limit settings still come from `auth`. Every
signup-enabled profile needs its own `allow_signup_in_production=True` in
production, and its effective signup role must not be admin-equivalent.
`signup_role` selects the new user's role. When it is unset, a profile declared
in `TenantMount.google` falls back to that mount's `default_user_role`, then to
the global `config.auth.default_user_role`. A profile kept in
`google_signup_profiles` retains its global-role fallback unless its
`signup_role` is set explicitly.

The Google token endpoint exchange and JWKS fetches are outbound HTTP calls
that use the `auth` egress profile. See the [Egress guide](../egress.md) to
route them through a proxy.

`google_allowed_domains=[]` accepts accounts without an `hd` restriction.
`google_require_nonce=True` requires the caller to provide the expected nonce
and requires the token claim to match it. A profile's `require_nonce=True`
enables this check only for that profile; `False` disables it there even when
the global setting is enabled. Every profile requires a usable
effective `client_id`, and Google sign-in requires an HTTPS `google_jwks_url`
in every environment.

`GoogleSignupProfile.tenant` (default `None`, meaning the default tenant)
selects which mount the profile provisions and links accounts in; it must be
the default tenant or a configured `TenantMount`, or startup validation
raises. Tenant-scoped rows mean a foreign-surface account cannot reach a mount
it does not belong to at all. See the
[Tenants guide](./tenants.md#google-sign-in-per-tenant) for a two-tenant
example.

### ID Token Sign-In

```text
POST {profile.path}
```

Request:

```json
{
  "id_token": "<google id token>",
  "nonce": "<optional expected nonce>"
}
```

The success response is the same `TokenResponse` returned by `POST /auth/login`,
including `access_token`, `token_type`, `expires_in`, `expires_at`, and
`csrf_token` when cookie authentication is enabled. The endpoint also sets the
same auth and CSRF cookies as password login.

By default this flow never creates a user. After verifying the Google signature
and claims, fast-domain first resolves an existing link by the Google `sub`
claim. For a first sign-in, it may link the credential to an existing user whose
email matches case-insensitively, but only after Google reports
`email_verified: true`. Once linked, `sub` remains the identity key; the stored
email is refreshed for operator visibility but is not used to rematch the
account.

When a Google identity resolves an unverified local account—through its
existing subject link or, on first sign-in, by tenant and email—fast-domain
reclaims the account: it rotates `token_version`, replaces its password with a
random secret, and marks it verified before issuing a token. Existing password
login stops working and previously issued access tokens are revoked. An
operator can restore password login with `reset_user_password()`. This
includes accounts created through `POST /auth/admin/users`, which start
unverified. A verified local account signs in without changing its password or
token version.
`allow_signup` controls new account creation; it does not prevent reclaiming an
existing account.

Google-provisioned users:

- use the verified, lower-cased Google email and set `is_verified=True`
- derive `display_name` from the Google `name` claim, then the email local part
- receive an Argon2id hash of a random, unreturned password
- an operator can set a password to add password login later.
  `uv run invoke user-passwd --email ...` forwards only `--email`, so it reaches
  users in `config.auth.tenant` only. For a user in another tenant run
  `uv run python -m fast_domain.auth.scripts.user_passwd --email ... --tenant T`
- do not copy the Google profile picture into `avatar_url`

The signup role is used only when the mount provisions a new user. A user
resolved through an existing Google link or matching verified email keeps the
role already stored on the account, including an admin role.

Provisioning logs the new database user ID and role at INFO without logging the
email or Google subject. Concurrent first sign-ins retry uniqueness conflicts
and resolve the user and link created by the winning request.

Multiple Google accounts may link to the same fast-domain user when their
verified emails match that user. Each Google `sub` can link to only one user.

Stable error details are:

- `400 GOOGLE_ID_TOKEN_INVALID`
- `403 GOOGLE_EMAIL_NOT_VERIFIED`
- `403 GOOGLE_DOMAIN_NOT_ALLOWED`
- `403 GOOGLE_ACCOUNT_NOT_REGISTERED`
- `403 GOOGLE_ACCOUNT_INACTIVE`
- `503 GOOGLE_JWKS_UNAVAILABLE`
- `429` with the same rate-limit body and `Retry-After` header as password login

These detail strings are stable constants that consumers may branch on.

Google sign-in reserves an attempt in the shared client-IP counter before it
verifies the credential, exactly as password login does, and a failed sign-in
keeps it counted. A `503 GOOGLE_JWKS_UNAVAILABLE` response is the exception: it
returns the reservation, so an outage of the Google key endpoint is not counted
as a failed attempt. A successful Google sign-in returns its own reservation but
does not clear that broad counter; successful password login clears its narrow
email+IP counter. When a browser-facing BFF
calls this endpoint, it must forward a sanitized client address from a trusted
proxy or explicitly tune `login_rate_limit_max_failed_by_ip`; otherwise all
users behind the BFF share one IP bucket. An unregistered account is not
recorded as a failure when Google signup is enabled because it is provisioned
instead.

## Google Authorization Code Sign-In

When a profile has an effective client secret (its own `client_secret`, or the
shared `google_client_secret` fallback), fast-domain additionally mounts that
profile's path followed by `/code`:

```text
POST {profile.path}/code
```

Set `allowed_redirect_uris` on the profile, or the shared
`google_allowed_redirect_uris` fallback, to the exact redirect URI allowlist.

The code route exchanges the authorization code server-side at
`google_token_endpoint` (default `https://oauth2.googleapis.com/token`) with a
10-second timeout. It accepts `code`, `redirect_uri`, optional `code_verifier`
for PKCE, and optional `nonce`. Redirect URIs must exactly match the effective
allowlist before any outbound request. Production code-route mounts require a
non-empty allowlist and HTTPS token endpoint.

Set `google_require_pkce=True` globally or `require_pkce=True` on a profile to
require a verifier matching RFC 7636 (`[A-Za-z0-9._~-]{43,128}`). The verifier
is checked before contacting Google. This catches clients that omit PKCE and
protects app-initiated flows whose authorization code is intercepted, but it
does not stop an attacker-crafted authorization URL because the attacker can
supply their own challenge. The default is `False` for compatibility.

Only the returned ID token is used. Access and refresh tokens are never stored,
logged, or returned, and the route never requests offline access. The same
client-IP rate limit reserves an attempt before the exchange. Invalid codes return
`GOOGLE_CODE_INVALID`, unlisted redirects return
`GOOGLE_REDIRECT_URI_NOT_ALLOWED`, and token endpoint network or 5xx failures
return `GOOGLE_TOKEN_ENDPOINT_UNAVAILABLE`; the first two stay counted as
failures, and an outage returns its reservation instead of counting.

When PKCE is required, a missing or malformed verifier returns
`GOOGLE_PKCE_REQUIRED` without contacting Google.

Tests can fake authorization-code exchanges with
`fast_domain.testing.mock_google_token_endpoint(monkeypatch, handler)`. The
handler receives the token endpoint URL and form data, returns an
`httpx.Response`, and the helper returns the captured requests. This is the
supported test seam; do not monkeypatch the route module's `httpx.AsyncClient`.
The counterpart for the MCP external IdP is
`fast_domain.testing.mock_external_idp(monkeypatch)` (see
[External IdP auth](../ai/README.md#testing-external-auth)).

The link model intentionally does not inherit from fastapi-users'
`SQLAlchemyBaseOAuthAccountTable`. That table requires provider access-token
storage, while both Google routes keep only an ID token and store no access
token, refresh token, or provider token expiration. This includes the
authorization code route described above: it performs the exchange server-side
but discards everything except the ID token.

Obtaining and retaining Google API access and refresh tokens, so the server can
later call Google APIs on the user's behalf, is a separate future design. That
is the piece not yet built, not the code exchange itself, and it can revisit
this integration deliberately.

## HS256 And RS256

HS256 remains the runtime default for backward compatibility and simple
single-service setups:

- signing and verification use `config.auth.secret_key`
- the same secret signs CSRF tokens
- changing it invalidates existing HS* access tokens, requiring users to log in again
- do not distribute this secret to untrusted browser/runtime environments
- for production, set a project-specific secret through environment or vault

For new production deployments, RS256 + JWKS is recommended when tokens may be
verified outside the API server, for example by a BFF, SSR middleware, API
gateway, worker, mobile backend, or another service. In that shape, only the API
server holds the private key, and verifiers use the public key from JWKS:

```python
def hook_config(config):
    config.auth.enable = True
    config.auth.algorithm = "RS256"
    config.auth.private_key = os.environ["FAST_DOMAIN_AUTH_PRIVATE_KEY"]
    config.auth.public_key = os.environ["FAST_DOMAIN_AUTH_PUBLIC_KEY"]
    # Still required with RS256: it signs CSRF tokens, and the FastAPI Users
    # manager base class requires it (never used for JWT signing in this mode;
    # fast-domain mounts no reset or verification routes).
    config.auth.secret_key = os.environ["FAST_DOMAIN_AUTH_SECRET_KEY"]
    config.auth.key_id = "mine-api-2026-05"
    config.auth.access_token_issuer = "mine-api"
    config.auth.access_token_audience = "mine-dashboard"
    return config
```

With RS256:

- access tokens are signed with `private_key`
- fast-domain validates incoming tokens with `public_key`
- `key_id` is emitted as JWT header `kid` when set
- `secret_key` is still required: it is the HMAC secret that signs CSRF tokens
  (see [CSRF Protection](#csrf-protection-for-cookie-authentication)), and the
  FastAPI Users manager base class also requires it, independent of the RS256
  signing keys; fast-domain mounts no password-reset or email-verification
  routes, so it never signs a JWT
- production safety checks require the private key, the public key, and
  `secret_key`, in every environment
- those checks also parse `public_key` as an RSA public key and confirm it
  matches `private_key`, so a copy-paste mix-up of the two (e.g. pointing
  `public_key` at the private key PEM) fails at startup instead of serving
  the private key from JWKS; if this pair was ever deployed, rotate both
  keys rather than just correcting the mismatch

Client applications such as browser apps and mobile apps may use token claims
for UI hints, but final authorization decisions should still happen on trusted
server-side code.

## JWKS Endpoint

When auth is enabled with an RS* algorithm and `public_key` is configured,
fast-domain exposes:

```text
GET /.well-known/jwks.json
```

The endpoint returns public JWK material only. It never returns
`private_key`, `secret_key`, or symmetric HS256 secrets.

Relevant settings:

- `config.auth.jwks_enabled`: default `True`
- `config.auth.jwks_path`: default `/.well-known/jwks.json`
- `config.auth.jwks_cache_control`: default `public, max-age=300`

The built-in JWKS response publishes the currently configured public key. During
key rotation, coordinate API and client deployment carefully: clients must fetch
the new `kid` / public key before they receive tokens signed by the new private
key, and old tokens should be allowed to expire before removing old verification
material from client-side caches.

## JWT Ops Tasks

When `config.auth.enable=True`, auth maintenance tasks are registered through
feature declaration.

Rename a tenant after updating its configured name:

```bash
uv run invoke auth.rename-tenant --from old-name --to new-name
uv run invoke auth.rename-tenant --from old-name --to new-name --execute
```

The task validates lowercase tenant slugs, reports per-table row counts, and
checks for user email and OAuth subject collisions before executing. An
executed rename invalidates login device cookies and rate-limit counters bound
to the old tenant name.

Inspect the effective JWT configuration without printing secret material:

```bash
uv run invoke auth.status
```

Run offline diagnostics:

```bash
uv run invoke auth.doctor \
  --expected-issuer mine-api \
  --expected-audience mine-dashboard
```

Run diagnostics with an online JWKS endpoint check:

```bash
uv run invoke auth.doctor \
  --base-url http://localhost:8110 \
  --expected-issuer mine-api \
  --expected-audience mine-dashboard
```

Use `--strict` when the command should exit non-zero on `fail` diagnostics.
Diagnostic levels are colorized on interactive terminals. Use `FORCE_COLOR=1`
or `CLICOLOR_FORCE=1` to force color when the terminal is not detected
automatically. Set `NO_COLOR=1` or pass `--no-color` to force plain text output
for logs and CI.

Generate an RS256 key pair:

```bash
uv run invoke auth.generate-rs256-keypair
```

Default output directory:

```text
<config.data_path>/secrets/auth
```

The key generation task:

- chooses a default `key_id` from project name, exec environment, and month
- chooses default issuer / audience from project name
- accepts `--issuer` and `--audience` when project-specific values should be emitted
- never prints private key or secret key contents
- reprints the config helper without overwriting when the target key pair already exists
- refuses partial existing key pairs unless `--force` is passed
- does not run during app startup or config loading
- keeps generated keys outside `uploads/`
- prints a compact `config_hook.py` helper and guarded `hook_config` call that read the generated PEM files by path

To use generated keys, load the PEM files from your project `config_hook.py`
or vault integration and assign the contents to `config.auth.private_key` and
`config.auth.public_key`. The command output is designed so the generated
helper can be copied into an existing hook and adjusted for project-specific
package, issuer, and audience values.

For example, downstream projects can emit custom claims in the snippet:

```bash
uv run invoke auth.generate-rs256-keypair \
  --issuer mine-api \
  --audience mine-dashboard
```

Example:

```python
from fast_domain.auth.ops import apply_rs256_key_files

def apply_auth_rs256_config(config):
    if not apply_rs256_key_files(config, key_id="fast_domain-dev-rs256-2026-05"):
        return

    config.auth.enable = True
    config.auth.access_token_issuer = "fast_domain-api"
    config.auth.access_token_audience = "fast_domain-client"
    config.auth.jwks_enabled = True


def hook_config(config):
    ...
    if config.package_name == "fast_domain":
        apply_auth_rs256_config(config)
    return config
```

`apply_rs256_key_files(config, key_id=..., key_dir=...)` owns the exists-check,
PEM read, and assignment of `config.auth.private_key` / `public_key` / `key_id`
/ `algorithm`; it returns `False` (and leaves `config` untouched) when either
key file is missing. `key_id` defaults to `default_auth_key_id(config)` and
`key_dir` defaults to `default_auth_key_dir(config)`
(`<config.data_path>/secrets/auth`). Project-specific policy such as issuer,
audience, expiry, and JWKS path/cache-control stays in the project's hook, as
shown above.

The boolean is for the caller to interpret, not a drop-in early return. The
`return` in the example is right for a freshly generated key pair, where
nothing else in the hook makes sense without the keys. When migrating an
existing hook that applies its policy (issuer, audience, expiry, JWKS, cookie
mode) unconditionally and gates only the key material on the files, keep that
structure: ignore the return value and keep setting `config.auth.algorithm`
yourself, because `apply_rs256_key_files` sets `algorithm` only on the path
where both files were found.

The stable HMAC secret used for CSRF signing and required by the FastAPI Users
manager base class (see `config.auth.secret_key` above) can be produced the same way with
`fast_domain.auth.ops.resolve_or_create_token_secret(data_path, env_var=...)`:
it prefers the given environment variable when set, then an existing
`<data_path>/secrets/auth/token-secret.key`, then generates and persists a new
one with mode `0600` on POSIX. Pass `create=False` to look the secret up
without side effects: the helper then creates no directory and no file, and
returns `None` when neither the environment variable nor a non-empty
`token-secret.key` provides a value. Under HS* algorithms this secret also
signs JWTs, so changing it invalidates existing access tokens and requires
users to log in again. Under RS* algorithms, JWTs use the private key, so
changing this secret does not invalidate them. The helper strips the stored
value when it reads the file. If you are replacing a hand-rolled
implementation, confirm the existing `token-secret.key` has no trailing newline
or whitespace first, since resolving the same file differently can change the
CSRF secret and, under HS*, invalidate existing JWTs.

The builtin security check `auth key files`
(`fast_domain.security_check.checks.auth.check_auth_key_files`, included in
`get_builtin_security_checks()`) validates the layout these helpers assume:

- Skipped with `PASS` when `config.auth.enable` is `False`.
- If a `token-secret.key` exists under `default_auth_key_dir(config)`, it is
  `FAIL` when readable or writable by group or other, regardless of
  `algorithm`; this check runs even when the RS*-only checks below are
  skipped, since the file can back `config.auth.secret_key` (the CSRF
  secret, and under HS* the JWT secret) either way. A missing file is not a
  finding, since `secret_key` may come from an environment variable instead.
- The remaining checks are skipped with `PASS` when the algorithm is not
  asymmetric (HS256 deployments have no RS* key files).
- `WARN` when either file is missing but `config.auth.private_key` and
  `public_key` are set inline (env or secret manager); permission checks are
  skipped.
- Missing key files are `FAIL` in production and `WARN` elsewhere, so a fresh
  development checkout that enables RS256 before running
  `auth.generate-rs256-keypair` is reported without failing the check.
- A file without a PEM header, a private key readable or writable by group or
  other, or a public key writable by group or other is `FAIL` in every
  environment. Mode checks are skipped with a `PASS` note on non-POSIX hosts.

`auth.status` also displays the recommended algorithm for new integrations,
recommended key directory, default `key_id`, and recommended issuer / audience.
When `auth.doctor` sees HS256, it reports the compatibility tradeoff as a
warning and prints a hint for `uv run invoke auth.generate-rs256-keypair`.
When it finds missing RS256 key material, it also prints the same generation
hint.

The built-in JWKS endpoint currently publishes the configured public key only.
If zero-downtime key rotation is required, treat multi-key JWKS publishing as a
separate design task. With a single configured key, replacing the key pair can
invalidate existing tokens for clients that can no longer verify the old `kid`.

## Required Authentication Configuration

Authentication no longer has runtime fallback credentials. Whenever
`config.auth.enable=True`, configure JWT material and at least one transport:

```python
def hook_config(config):
    config.auth.enable = True
    config.auth.secret_key = os.environ["FAST_DOMAIN_AUTH_SECRET_KEY"]
    config.auth.enable_bearer = True
    config.auth.enable_cookie = True
    config.auth.cookie_secure = True
    return config
```

Fast-domain rejects startup in every environment when an enabled HS* algorithm
has no secret or uses `CHANGE_THIS_SECRET_KEY`, an enabled RS* algorithm lacks
either key or the `secret_key` required by the FastAPI Users manager base
class, an HS* secret is shorter than 32 UTF-8 bytes, an effective auth mount
audience is empty, or both Bearer and Cookie transports are disabled. It also
rejects `admin123` as an admin password in every environment.

Public registration is disabled by default, cookies are secure by default, and
login rate limiting is enabled by default. For local HTTP development, set
`config.auth.cookie_secure=False` explicitly. Set
`config.auth.allow_user_registration=True` only when public signup is part of
the application contract.

`config.auth.default_admin_password` defaults to `None`. Supply an explicit
password to `create_admin_user()` or configure a project-specific value before
using the non-interactive create-admin command.

A deployment serving more than one tenant configures `tenant_mounts` alongside
the default mount:

```python
from fast_domain.auth.config import TenantMount


def hook_config(config):
    config.auth.enable = True
    config.auth.secret_key = os.environ["FAST_DOMAIN_AUTH_SECRET_KEY"]
    config.auth.tenant_mounts = [
        TenantMount(tenant="tokinuri", base_path="/api/tokinuri/auth"),
        TenantMount(tenant="animatome", base_path="/api/animatome/auth"),
    ]
    return config
```

See the [Tenants guide](./tenants.md) for `TenantMount` field defaults,
production safety checks, and deployment guidance.

Shared `/media/assets/*` routes accept tokens and cookies from every configured auth mount.

## Production Safety Checks

When `config.exec_env` is `prod` or `production` and `config.auth.enable=True`,
fast-domain fails fast for unsafe auth defaults. Validation runs at
startup: `create_app()` runs it through `config.validate_http_security()`, and
`configure_auth()` runs it when the auth router is built. It does not re-run on
every request.

Required production settings:

- for HS* algorithms, `config.auth.secret_key` must be set and must not be
  `CHANGE_THIS_SECRET_KEY`, and must be at least 32 UTF-8 bytes
- for RS* algorithms, `config.auth.private_key` and `config.auth.public_key`
  must be set, and `config.auth.secret_key` is still required (and must not be
  `CHANGE_THIS_SECRET_KEY`) as the HMAC secret required by the FastAPI Users
  manager base class
- if cookie auth is enabled, `config.auth.cookie_secure` must be `True`
- if cookie auth is enabled, `config.auth.cookie_httponly` and
  `config.auth.csrf_enabled` must be `True`
- every auth mount must have a non-empty effective `access_token_audience`
- regardless of environment, `config.auth.cookie_samesite="none"` requires
  `config.auth.cookie_secure=True`
- public registration requires explicit opt-in:
  - `config.auth.allow_user_registration=True`
  - `config.auth.allow_user_registration_in_production=True`
- regardless of environment, every mount with registration enabled (the
  default mount and each `tenant_mounts` entry with
  `allow_user_registration=True`) must resolve a `default_user_role` that is
  not admin-equivalent
- Google signup requires explicit opt-in per profile: each signup-enabled
  `GoogleSignupProfile` needs its own `allow_signup_in_production=True`
- regardless of environment, no mount may set `allow_password_login=False`
  together with `allow_user_registration=True`

Recommended production baseline:

```python
def hook_config(config):
    config.exec_env = "production"
    config.auth.enable = True
    config.auth.secret_key = os.environ["FAST_DOMAIN_AUTH_SECRET_KEY"]
    config.auth.enable_cookie = True
    config.auth.cookie_secure = True
    config.auth.allow_user_registration = False
    return config
```

`auth.create-admin` rejects the built-in `admin123` password in every environment.
Set `config.auth.default_admin_password` to a project-specific strong password
before running the task.

## Current Recommendation For Asset Media

For browser media rendering, the current recommended flow is cookie-based auth.

Reason:

- browser `<img>`, `<audio>`, and `<video>` requests naturally send cookies
- browser media tags do not naturally send Bearer headers
- asset delivery now uses `GET /media/assets/{id}` with optional auth based on asset visibility

`/media/assets/*` is a shared surface that accepts tokens and cookies from every configured auth mount.

Recommended browser flow:

1. login through `/auth/login`
2. receive auth cookie
3. render `content_url` from the asset response
4. browser requests `/media/assets/{id}` with the cookie

## Stream-Safe Auth For SSE And Long Polling

Streaming endpoints must not use route-level auth dependencies that keep a DB
session alive for the full response lifetime. Resolve auth before constructing
the stream:

```python
from fastapi import Request
from fastapi.responses import StreamingResponse

from fast_domain.auth.streaming import resolve_stream_auth_user


@router.get("/events")
async def events(request: Request):
    user = await resolve_stream_auth_user(request, required_role="admin")

    async def body():
        yield f"data: hello {user.email}\n\n"

    return StreamingResponse(body(), media_type="text/event-stream")
```

`resolve_stream_auth_user()` honors the configured Bearer and Cookie transports,
trying the cookie if a Bearer token does not resolve a user. It requires an
active user, optionally enforces a role, respects
`dependency_overrides[get_async_db_session]` in tests, and returns detached user
data. If stream work needs database reads, open short-lived sessions inside the
stream loop instead of keeping the auth session.

Both `resolve_stream_auth_user()` and `resolve_stream_auth_user_optional()`
accept an optional `tenant` (default: the default tenant). When set, they
select that tenant's JWT strategy and cookie name and scope the user lookup to
the tenant. A token or cookie from another tenant therefore resolves no user:
`resolve_stream_auth_user_optional()` returns `None` and
`resolve_stream_auth_user()` raises `401`. `resolve_stream_auth_user()` also
rejects a resolved user whose tenant does not match with `403 TENANT_MISMATCH`
as a backstop that clients do not normally see;
`resolve_stream_auth_user_optional()` never raises `403`. `required_role` is
still evaluated with the built-in role hierarchy (`admin` > `user`), checked
after the tenant check. See the
[Tenants guide](./tenants.md#stream-safe-auth-with-tenants) for an example.

## External IdP Tokens (MCP Guard Only)

When `config.ai.external_auth` is set, the HTTP MCP mount additionally accepts a
JWT access token issued by an external IdP (for example Auth0, for ChatGPT web).
An extra mount of `config.ai.mounts` accepts the tokens of its own
`external_auth` in the same way; with `accept_admin_tokens=False` it accepts
nothing else.
Such tokens are accepted by the MCP guard only: they are not fast-domain access
tokens, no `auth_users` row is read or written for them, and every REST route
(for example `GET /auth/me`) and every `resolve_stream_auth_user()` caller
rejects them with `401`. fast-domain is an OAuth protected resource, not an
authorization server. See [External IdP auth](../ai/README.md#external-idp-auth).

Google sign-in and the MCP external IdP verifier share one JWKS cache,
`fast_domain/auth/jwks_cache.py`. Its 30 second failure cooldown and its
stale-on-error bound apply to Google sign-in as well: while the Google JWKS
cannot be fetched, a key set older than `google_jwks_cache_seconds` still serves
the `kid` values it contains for up to `min(google_jwks_cache_seconds, 300)`
seconds, and other `kid` values answer `503 GOOGLE_JWKS_UNAVAILABLE`. See
[the JWKS cache paragraph](../ai/README.md#what-is-verified) for the details.

## Dependencies

Main dependencies:

- `get_current_active_user` — active ユーザーを要求する（通常の認証保護に使用）
- `get_current_user_with_role(...)` — 指定ロールを要求する
- `require_any_role(...)` — 明示的なロール許可リストのいずれかを要求する
- `require_admin` — admin ロール専用エンドポイントに使用（`Depends(require_admin)` として渡す。呼び出さない）
- `get_optional_user` — 任意認証（未ログイン・無効 token・inactive user は None で通過）
- `get_optional_user_any_mount` - request-based optional auth across every configured mount; anonymous, invalid-token, and inactive-user requests return `None`

`get_current_active_user`, `get_current_user_with_role(...)`,
`require_any_role(...)`, `require_admin`, and `get_optional_user` are
platform-mount dependencies: they are always bound to the default tenant,
regardless of any configured `config.auth.tenant_mounts`.

`require_admin` is already the dependency function, not a factory, so pass it to
`Depends` directly. `Depends(require_admin())` calls it and hands the result to
`Depends`, which breaks the route. Only `get_current_user_with_role(...)`,
`require_any_role(...)`, `require_tenant(...)`, `require_tenant_role(...)`, and
`require_capability(...)`
are called to build a dependency:

```python
from fastapi import APIRouter, Depends

from fast_domain.auth.dependencies import require_admin
from fast_domain.auth.models import User

router = APIRouter()


@router.get("/admin-only")
async def admin_only(user: User = Depends(require_admin)):
    return {"user_id": user.id}
```

`get_optional_user_any_mount` is the exception: it resolves an active caller
from every configured mount.

- `require_tenant(tenant)` — requires an active user authenticated through
  `tenant`'s auth mount. Over HTTP a foreign-tenant token fails the audience
  check or the tenant-scoped user lookup, so clients get `401`. The dependency
  also asserts the resolved user's tenant and raises `403 TENANT_MISMATCH` as a
  backstop, which is reached when it is called directly with a user
- `is_tenant_member(user, tenant)` — returns whether the user belongs to the
  normalized tenant; this is also the membership predicate used by
  `require_tenant`
- `require_feature_enabled(is_enabled)` — builds a dependency that returns
  `404` while its zero-argument callable reports the feature as disabled
- `require_tenant_role(tenant, *roles, include_admin=False)` — composes
  `require_tenant(tenant)` with the allowlist semantics of
  `require_any_role(...)`; `include_admin` defaults to `False` here because
  tenant surfaces have no admins
- `require_capability(tenant, name)` — composes `require_tenant(tenant)` with
  an async lookup of the user's boolean capability; a missing or false value
  raises `403 CAPABILITY_REQUIRED`
- `get_optional_user_for(tenant)` — the tenant-scoped counterpart of
  `get_optional_user`; returns `None` for anonymous, invalid-token, and
  inactive requests on that tenant's mount

See the [Tenants guide](./tenants.md#require_tenant-and-require_tenant_role)
for usage on application routers.

`require_any_role(*roles, include_admin=True)` normalizes both the configured
roles and the active user's role with `normalize_role()`, then compares them
directly. Admin is allowed implicitly by default. Pass `include_admin=False` for
strict isolation; explicitly listing `admin` still allows it. An empty effective
allowlist is rejected when the dependency is constructed.

Legacy `get_current_superuser` is removed.

- fast-domain authorization should use `role` based dependencies only
- do not add new endpoint protection based on `is_superuser`

`get_optional_user` is the key dependency for default-mount endpoints that allow both anonymous and authenticated access depending on business rules. Shared asset media delivery with `public` / `authenticated` / `admin` visibility uses `get_optional_user_any_mount`.

Import dependencies from their concrete module:

```python
from fast_domain.auth.dependencies import (
    get_optional_user,
    get_optional_user_any_mount,
    require_admin,
)
```

The `fast_domain.auth` package root re-exports only `is_tenant_member`, and
imports it from `fast_domain.auth.dependencies` on first access rather than at
package import. It re-exports no other runtime dependency, to reduce circular
import risk.

`UserCreate` is the FastAPI Users manager input schema, used by the register
and admin routes. The main fast-domain admin and profile APIs use
`ManagedUserRead`, `PublicUserCreate`, `AdminUserCreate`, `AdminUserUpdate`,
and `ProfileUpdateRequest`.

## Testing Notes

For Bearer-based endpoint tests, use:

- `authenticated_request(...)`

For cookie-based endpoint tests, use:

1. `create_test_user_with_role(...)`
2. `client.get(...)` after login
3. for `POST` / `PATCH` / `PUT` / `DELETE`, send the returned `csrf_token`

The login helper leaves the auth cookie on the test client, which matches browser behavior.
It also returns `csrf_token` (`None` when no mount serves the tenant).

`create_app()` adds `CookieCSRFMiddleware` when `config.auth.enable=True`, and
`configure_middleware(app)` does the same for a hand-built app. On such an app a
plain `client.post()` after cookie login is rejected with `403`, because the
request carries the auth cookie without an `X-CSRF-Token`. Send the token with a
trusted `Origin` (with empty `csrf_trusted_origins`, the API's own origin, which
is `http://testserver` for `TestClient`):

```python
from fast_domain.auth.csrf import CSRF_HEADER_NAME

auth_data = create_test_user_with_role(client, role="admin")
response = client.post(
    "/items",
    json={"name": "example"},
    headers={
        "Origin": "http://testserver",
        CSRF_HEADER_NAME: auth_data["csrf_token"],
    },
)
# The response carries a replacement token for the next unsafe request, even
# when the endpoint returns 4xx after CSRF validation passes.
next_token = response.headers[CSRF_HEADER_NAME]
```

The `auth_api_client` fixture builds a bare `FastAPI()` that includes only the
auth router, so it has no CSRF middleware and plain requests pass. Tests that
exercise the CSRF flow must build the app with `configure_middleware(app)`, as
`tests/integration_tests/test_cookie_csrf.py` does.

## Open Decisions

Gaps found during the 2026-09 review of the user management code. They are
product decisions rather than defects, so they are recorded here until each
one is decided and turned into an issue. Remove an item when it lands.

1. **No password recovery or email verification.** No forgot-password,
   reset-password, or verify route is mounted. Google-provisioned accounts
   hold a random password, and the only way to set one is the operator
   `user-passwd` CLI. Password registration never sets `is_verified`, so an
   account can be registered with someone else's address. fast-domain has no
   mail-sending facility; deciding where mail is sent from comes first.
2. **No deactivate-then-purge policy.** Self-service account deletion is
   available when a mount opts in, and deletion hooks let each domain remove
   owned rows before the auth user is deleted. Deletion remains a hard delete;
   there is no `deactivated_at` field or scheduled purge. A retention policy
   needs a migration and a purge job.
3. **Registration responses enumerate existing accounts.**
   `REGISTER_USER_ALREADY_EXISTS` reveals whether an email is registered; a
   non-enumerating response remains an open decision.
4. **No durable audit trail for platform admin actions.** Account deletion is
   logged at INFO with user id, tenant, and actor id, but role changes and
   deactivation are not logged and no durable audit record is retained. The
   error log feature is a possible sink.

Minor: the password policy is `min_length=8` only (`validate_password` is not
overridden). Public registration and the admin user-management API reject a
blank `display_name`. The email local part is used only when Google provisioning
has no usable `name` claim or admin creation has no explicit display name (for
example, `auth.create-admin` without `--display-name`); that fallback can expose
part of an email address wherever display names are public.

## Related Guides

- [Tenants](./tenants.md)
- [Authentication Migration](./migration.md)
- [Egress Guide](../egress.md)
- [Assets Guide](../assets/README.md)
- [Files Guide](../files/README.md)
- [Testing Guide](../testing/README.md)
