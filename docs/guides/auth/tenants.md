# Tenant Mounts

This guide covers per-tenant auth mounts: audience-bound tokens, per-mount
cookies, `require_tenant` / `require_tenant_role`, and deployment guidance.
For the `(tenant, email)` identity rule and the platform admin API, see the
[Authentication Guide](./README.md#tenants).

## What A Tenant Is

A tenant is a fixed identity boundary configured at mount time. Every user row
belongs to exactly one tenant (`(tenant, email)` is the unique identity), and
every auth mount is bound to exactly one tenant for its lifetime — a
deployment does not switch a mount's tenant at runtime.

Two facts make tenant isolation something to build, not a property that falls
out of the data model alone:

- every mount shares the JWT secret and the user table (per-tenant signing
  keys are out of scope). A token minted for tenant A carries a valid user id, so a tenant B
  route that only checks "is this user active" would accept it unless
  something also checks the tenant.
- cookies are per-host, not per-tenant, by default. Two tenants on one host
  need distinct cookie names or they overwrite each other's session cookie.

fast-domain addresses both: each mount validates only its own JWT audience,
and each mount uses its own cookie names.

## The Default Mount And `TenantMount`

The existing global settings describe one mount — the default (operator)
mount, named by `config.auth.tenant` (default `"default"`) at
`config.auth.base_path` (default `/auth`):

- `config.auth.access_token_audience`
- `config.auth.cookie_name`
- `config.auth.csrf_cookie_name`
- `config.auth.login_device_cookie_name`
- `config.auth.default_user_role`
- `config.auth.allow_user_registration` / `allow_user_registration_in_production`
- `config.auth.allow_self_deletion`
- `config.auth.self_deletion_max_token_age_seconds`
- `config.auth.allow_password_login`

Additional mounts are configured with `config.auth.tenant_mounts`:

```python
from fast_domain.auth.config import TenantMount


def hook_config(config):
    config.auth.enable = True
    config.auth.tenant_mounts = [
        TenantMount(tenant="tokinuri", base_path="/api/tokinuri/auth"),
        TenantMount(tenant="animatome", base_path="/api/animatome/auth"),
    ]
    return config
```

`TenantMount` fields:

- `tenant`: the tenant name for this mount.
- `base_path`: the exact absolute path prefix for this mount's routes, e.g.
  `/api/tokinuri/auth`. Must be non-empty, unique across the default mount and
  every other `TenantMount`, and none may be a path-segment prefix of another
  (`/a/auth` and `/a/auth/sub` collide; `/a/auth` and `/ab/auth` do not).
- `audience`: JWT audience for this mount's tokens. Defaults to
  `f"fast-domain:{tenant}"`. Effective audiences must be pairwise disjoint
  across the default mount and every `TenantMount` — a token minted for one
  tenant must never validate for another.
- `cookie_name`: defaults to `f"{tenant}_access_token"`.
- `csrf_cookie_name`: defaults to `f"{tenant}_csrf_token"`.
- `login_device_cookie_name`: name of the device cookie that this mount's
  password login issues for rate limiting (see
  [Login Rate Limit Contract](./README.md#login-rate-limit-contract)). Defaults
  to `f"{tenant}_login_device_cookie"`.
- `default_user_role`: defaults to `config.auth.default_user_role`.
- `google`: optional `GoogleSignupProfile` for a Google route on this mount.
  Its path defaults to `{base_path}/google`, its tenant defaults to the mount's
  tenant, and its signup role falls back to this mount's `default_user_role`.
- `allow_user_registration` / `allow_user_registration_in_production`: same
  semantics as the global settings, evaluated per mount. Registration in
  production requires the mount's own `_in_production` opt-in.
- `allow_self_deletion`: mounts `DELETE {base_path}/me` when `True`; defaults
  to `False`.
- `self_deletion_max_token_age_seconds`: how old, measured from the token's
  `iat`, the access token may be when it deletes the account through
  `DELETE {base_path}/me`; an older token gets `403 REAUTHENTICATION_REQUIRED`.
  `None` (the default) inherits `config.auth.self_deletion_max_token_age_seconds`
  (default `600`). Must be positive.
- `allow_password_login`: mounts `POST {base_path}/login` when `True`; defaults
  to `True`. Set it to `False` on a Google-only mount so the password route
  returns `404` before any hashing. It cannot be combined with
  `allow_user_registration=True`.

Settings that stay global and shared across every mount: secret and key
material, algorithm, expiry, issuer, `include_iat`, `include_role`, transport
enable flags, cookie secure/httponly/samesite, CSRF trusted origins and TTL,
rate-limit settings, and JWKS. A per-tenant signing key is out of scope —
audience separation is the isolation mechanism, and keys stay shared.

`config.auth.validate_production_safety()` checks, in every environment when
`config.auth.enable=True`:

- tenant names are unique across the default mount and every `TenantMount`
- `base_path` values are non-empty, unique, and none is a prefix of another
- effective audiences are pairwise disjoint
- effective `cookie_name`, `csrf_cookie_name`, and `login_device_cookie_name`
  values share one namespace and must all be unique — no two of them may be
  equal, whether they belong to different mounts or to the same mount. The
  login device cookie name is checked even when
  `config.auth.login_device_cookie_enabled=False`
- no mount sets `allow_self_deletion=True` while `config.auth.access_token_include_iat`
  is `False`, and every `self_deletion_max_token_age_seconds` is a positive integer

A misconfigured deployment fails startup with a clear error rather than
silently sharing a cookie or audience between tenants.

## Routes Mounted Per Tenant

The default mount exposes `POST /auth/login`, `POST /auth/logout`,
authenticated `POST /auth/logout-all`, `GET /auth/csrf`, `POST /auth/register`
(when allowed), `GET /auth/me`, `PATCH /auth/profile`, the admin API, and any
Google signup profiles mounted on this tenant, as documented in the
[Authentication Guide](./README.md).

For each `TenantMount`, fast-domain mounts the same login/logout/logout-all, CSRF,
profile, and (when `allow_user_registration=True`) register routes under that
mount's `base_path`:

```text
POST   {base_path}/login   (omitted when the mount sets allow_password_login=False)
POST   {base_path}/logout
POST   {base_path}/logout-all   (authenticated; revokes all user tokens)
GET    {base_path}/csrf
POST   {base_path}/register   (only when the mount allows registration)
GET    {base_path}/me
PATCH  {base_path}/profile
DELETE {base_path}/me        (only when self-deletion is enabled)
```

The default mount uses `config.auth.allow_self_deletion`; each additional
mount opts in independently with `TenantMount.allow_self_deletion`, and may set
its own `self_deletion_max_token_age_seconds`. See the
[Authentication Guide](./README.md#account-deletion) for deletion hooks,
responses, the recent-token requirement, and cookie behavior.

`/logout` only clears cookies. `/logout-all` rotates the authenticated user's
`token_version`, revoking all outstanding tokens across devices, including the
token used for that request.

The admin API is intentionally asymmetric: `POST|GET|PATCH|DELETE
/auth/admin/users*` exists only on the default mount, never under a
`TenantMount.base_path`. Admin is a platform role held only by accounts in the
default tenant; tenant surfaces have no admins. The admin API takes the target
tenant as an explicit request parameter (`POST /auth/admin/users` requires
`tenant` in the body; `GET /auth/admin/users` accepts an optional `tenant`
query filter) rather than being mounted per tenant. `PUT` and `DELETE` on
`/auth/admin/users/{user_id}/capabilities/{name}` accept an optional `tenant`
query parameter. On these two routes, an invalid capability name returns
`400 INVALID_CAPABILITY_NAME`, an invalid tenant returns `400 INVALID_TENANT`,
a missing target user returns `404 USER_NOT_FOUND`, and a tenant that does not
match the target user's tenant returns `409 CAPABILITY_TENANT_MISMATCH`.
`DELETE` without `tenant` remains idempotent and returns `204` for any user id.
`GET /auth/admin/users?capability=<name>` lists only users whose named
capability is true. JWKS is mounted once, independent of any tenant mount.

## Admin Scope

Decision (2026-09-04): tenants have no admins. `admin` is a platform role held
only by accounts in the default tenant, the admin API exists only on the
default mount, and it takes the target tenant as an explicit parameter.
fast-domain#370 enforces the rule at create and update time.

Why: every product surface is administered from the operator dashboard, and
consumer surfaces expose no admin pages. With one kind of admin there is no
per-query "my tenant, unless platform admin" branch to get wrong: tenant-scoped
routes are unconditional, and the only cross-tenant surface is the small,
explicit `/auth/admin/*` set.

What the audience wall already guarantees: an account with `role="admin"` in
tenant X can authenticate only at X's mount, so its token carries X's audience
and every default-mount route, including `/auth/admin/*`, rejects it with 401.
Such an account has no more reach than a regular X user. The enforcement in
fast-domain#370 keeps the documented invariant true in the database; it does
not close an escalation path, because none exists.

### Deferred: a two-tier admin model

A tenant may one day need its own administrators (for example when a consumer
product is handed to a separate operator). The audience wall makes that cheap,
and the design was settled at the same time as the decision above so it is not
re-derived later:

- keep the meaning of `admin` as "admin of my tenant". The default tenant's
  admin is the platform admin only because `/auth/admin/*` is mounted there.
- `TenantMount.enable_admin_api: bool = False`, opt-in per mount, so consumer
  hosts keep exposing no admin surface unless a deployment turns it on.
- a tenant admin router at `{base_path}/admin/users*` built from the same
  handlers as the platform router, with the tenant fixed to the mount: no
  `tenant` field in request bodies, the list filter forced to the mount's
  tenant, and the routes guarded by `require_tenant(tenant)` plus an admin role
  check.
- `require_tenant_role(..., include_admin=True)` becomes the default so tenant
  admins pass tenant role gates.
- Google `signup_role` stays non-admin-equivalent, so self-registration can
  never mint an admin, and a tenant admin can create accounts only inside its
  own tenant, so no path creates a platform admin.
- fast-domain#370's "admin only in the default tenant" rule is replaced by
  "admin is scoped to the account's tenant" when this lands.

Record any change to this decision here.

## `require_tenant` And `require_tenant_role`

Application routers that belong to a specific tenant surface should declare
that tenant explicitly, rather than relying on `get_current_active_user`
(which is bound to the default tenant):

```python
from fastapi import APIRouter, Depends

from fast_domain.auth.dependencies import require_tenant
from fast_domain.auth.models import User

router = APIRouter()


@router.get("/tokinuri/dashboard")
async def dashboard(user: User = Depends(require_tenant("tokinuri"))):
    return {"user_id": user.id}
```

`require_tenant(tenant)` resolves the user through that tenant's
`current_active_user` dependency — so the presented token's audience must
already match the tenant's audience — and then asserts
`normalize_tenant(user.tenant) == tenant`. Over HTTP a foreign-tenant token
never reaches that assertion: it fails the audience check or the tenant-scoped
user lookup, so the client gets `401`. The assertion is a backstop that raises
`403` with the stable detail `TENANT_MISMATCH` when the dependency is called
directly with a user. It is intentionally redundant with the audience check:
keep both, so that a misconfigured deployment still fails closed instead of
letting a foreign-tenant user through.

`require_tenant_role(tenant, *roles, include_admin=False)` composes
`require_tenant(tenant)` with the allowlist semantics of `require_any_role`:

```python
from fast_domain.auth.dependencies import require_tenant_role

editor_only = require_tenant_role("tokinuri", "editor")
```

Unlike `require_any_role`, `include_admin` defaults to `False` here, because
tenant surfaces have no admins — admin is a default-mount-only role.

`require_capability(tenant, name)` also composes with `require_tenant(tenant)`
and permits the request only when that user's capability is true. Capability
names are lowercase slugs of 1 to 64 characters using `a-z`, `0-9`, `_`, or
`-`. A missing or false value raises `403 CAPABILITY_REQUIRED`. The lookup is
cached only in the current request, so changes are visible to the next request:

```python
from fastapi import APIRouter, Depends

from fast_domain.auth.dependencies import require_capability
from fast_domain.auth.models import User

require_sync_access = require_capability("tokinuri", "sync_access")
router = APIRouter()


@router.post("/tokinuri/sync")
async def sync_data(user: User = Depends(require_sync_access)):
    return {"user_id": user.id}
```

`get_optional_user_for(tenant)` is the tenant-scoped counterpart of
`get_optional_user`: it wraps `backend.get_current_optional_user_for(tenant)`
the same way `require_tenant(tenant)` wraps `get_current_active_user_for(tenant)`,
so tenant surfaces have an optional-auth dependency, too:

```python
from fastapi import APIRouter, Depends

from fast_domain.auth.dependencies import get_optional_user_for
from fast_domain.auth.models import User

router = APIRouter()

get_tokinuri_optional_user = get_optional_user_for("tokinuri")


@router.get("/tokinuri/items")
async def list_items(user: User | None = Depends(get_tokinuri_optional_user)):
    if user:
        return get_items_for_user(user.id)
    return get_public_items()
```

Like `get_optional_user`, it returns `None` for anonymous, invalid-token, and
inactive-user requests rather than raising.

### Shared Optional Authentication

`get_optional_user_any_mount` resolves an active user from any configured auth
mount. It is Request-based like the stream helpers because it tries the
request's Bearer token first, then the mount-specific cookie if that token does
not resolve a user.
Use it only for shared surfaces such as `/media/assets/*`; it does not make a
tenant user an admin, so ADMIN asset visibility remains unavailable to tenant
tokens.

`require_admin`, `get_current_user_with_role(...)`, `require_any_role(...)`,
and `get_optional_user` remain bound to the default tenant; they are
platform-mount dependencies, documented in the
[Authentication Guide's Dependencies section](./README.md#dependencies).

## Host Versus Path-Prefix Deployment

A `TenantMount` may be reached either by placing it on its own host (via a
reverse proxy that routes by hostname to the same fast-domain process) or by
giving it a distinct `base_path` prefix on a shared host. Both are valid;
the choice does not affect isolation, since isolation comes from the audience
and cookie separation, not from the transport topology.

The cookie collision this design solves specifically concerns the
shared-host, shared-path case: before per-mount cookie names, two tenants on
one host with the same cookie name would overwrite each other's session
cookie on every login, because `apply_login_cookie` set no `path` or `domain`
and `cookie_name` was one process-wide value. With per-mount cookie names
(`{tenant}_access_token` by default), two mounts' cookies coexist on one host
without needing a `path`/`domain` split, and logging out of one mount clears
only its own cookie.

## Google Sign-In Per Tenant

`GoogleSignupProfile.tenant` selects which mount a Google sign-in profile
provisions and links accounts in. `None` (the default) means the default
tenant. A profile's tenant must be the default tenant or a configured
`TenantMount` entry, or `validate_production_safety()` raises at startup.

```python
from fast_domain.auth.config import GoogleSignupProfile, TenantMount


def hook_config(config):
    config.auth.enable = True
    config.auth.google_client_id = os.environ["GOOGLE_CLIENT_ID"]
    config.auth.tenant_mounts = [
        TenantMount(
            tenant="tokinuri",
            base_path="/api/tokinuri/auth",
            default_user_role="visitor",
            google=GoogleSignupProfile(
                allow_signup=True,
                allow_signup_in_production=True,
            ),
        ),
    ]
    return config
```

All lookups, provisioning, link creation, and cookie emission for that profile
use the profile's tenant. A profile declared in `TenantMount.google` mounts at
`{base_path}/google` by default and uses the mount's `default_user_role` when
`signup_role` is unset. Profiles in `google_signup_profiles` remain supported
and retain their global role fallback. The same Google `sub` (subject) can
link to a different fast-domain user in each tenant it is linked to, because
`OAuthAccount` uniqueness is scoped to `(tenant, provider, subject)`. With
tenant-scoped rows, a foreign-surface account cannot reach a mount it does not
belong to at all.

## Stream-Safe Auth With Tenants

`resolve_stream_auth_user_optional(request, tenant=None)` and
`resolve_stream_auth_user(request, *, required_role=None, tenant=None)` accept
an explicit `tenant`. When set, they select that tenant's JWT strategy and
cookie name, and scope the user lookup to the tenant. A token or cookie from
another tenant therefore resolves no user, so `resolve_stream_auth_user`
raises `401` and `resolve_stream_auth_user_optional` returns `None`.
`resolve_stream_auth_user` also rejects a resolved user whose `tenant` does not
match with `403 TENANT_MISMATCH` as a backstop:

```python
from fast_domain.auth.streaming import resolve_stream_auth_user


@router.get("/tokinuri/events")
async def events(request: Request):
    user = await resolve_stream_auth_user(request, tenant="tokinuri")
    ...
```

`required_role` is still checked with the built-in role hierarchy
(`admin` > `user`), evaluated after the tenant check.

`resolve_stream_auth_user_optional` returns `None` for an inactive account,
matching `get_optional_user`; `resolve_stream_auth_user` keeps raising `401`
for that case.

## Testing Two Mounts

```python
from fast_domain.auth.config import TenantMount
from fast_domain.testing import create_test_user_with_role


def test_two_tenant_mounts_are_isolated(test_config, async_db_test, db_test):
    test_config.auth.tenant_mounts = [
        TenantMount(
            tenant="a",
            base_path="/a/auth",
            allow_user_registration=True,
            allow_user_registration_in_production=True,
        ),
        TenantMount(
            tenant="b",
            base_path="/b/auth",
            allow_user_registration=True,
            allow_user_registration_in_production=True,
        ),
    ]

    from fastapi import FastAPI

    from fast_domain.auth.api.routes import create_auth_router
    from fast_domain.testing import create_auth_test_client

    app = FastAPI()
    app.include_router(create_auth_router())
    client = create_auth_test_client(
        app,
        async_db_test,
        sync_db_session=db_test,
        tenant_mounts=test_config.auth.tenant_mounts,
    )

    a_user = create_test_user_with_role(client, email="same@example.com", tenant="a")
    b_user = create_test_user_with_role(client, email="same@example.com", tenant="b")

    assert a_user["access_token"] != b_user["access_token"]
```

Apply `tenant_mounts` to `config.auth.tenant_mounts` (directly, or through
`test_config`) **before** building the app's auth router with
`create_auth_router()` — that is the point at which fast-domain decides which
mount routers exist on the app. `create_auth_test_client(...,
tenant_mounts=...)` re-applies the same list before rebuilding the mount
registry that backs `require_tenant`, `resolve_stream_auth_user`, and the
other tenant-scoped dependencies, so passing the same list to both keeps them
in sync. `create_test_user_with_role(client, ..., tenant=..., base_path=...)`
logs in through the mount whose tenant matches (default: the default mount);
pass `base_path` explicitly when the mount is not registered on
`config.auth.tenant_mounts`. When neither a registered mount nor an explicit
`base_path` is available for a non-default tenant, it falls back to creating
the account directly (bypassing the API) and returns `access_token=None`,
since there is no mount to log in through.

## Renaming The Default Tenant

Renaming `config.auth.tenant` after a deployment has already run with the
literal `"default"` value, or changing a `TenantMount.tenant` that has rows,
requires a data rename after updating configuration. Run
`uv run invoke auth.rename-tenant --from OLD --to NEW` to inspect
the affected row counts, then add `--execute` to update `auth_users` and
`auth_oauth_accounts` in one transaction. The task refuses invalid slugs and
checks both unique constraints before changing either table. Execution
invalidates login device cookies and rate-limit counters bound to the old
tenant name.

For a caller-supplied database connection, use the public operation directly:

```python
from fast_domain.auth.ops import rename_tenant

with engine.begin() as connection:
    result = rename_tenant(connection, "default", "internal", execute=True)
```

`rename_tenant` never begins, commits, or rolls back a transaction. The caller
owns the transaction, and the collision checks and updates run inside it. A
concurrent insert can still race with the collision checks and raise an
`IntegrityError` from a unique constraint. Repeating a successful rename is
safe: with no remaining source rows, it returns zero counts and no collisions.

## Related Guides

- [Authentication Guide](./README.md)
- [Client Guide](./client_guide.md)
- [Testing Guide](../testing/README.md)
