# Authentication Implementation Check

This file keeps the implementation notes about `fast_domain.auth` that no other
guide records. It does not list settings, endpoints, tasks, or tests. The code
is the reference for those, and the guides below describe them.

## Where To Look

- [Authentication Guide](./README.md): endpoints and their error codes, the
  authorization policy, settings, access tokens, CSRF, rate limiting, Google
  sign-in, dependencies, production safety checks, and the `auth.*` tasks for
  keys, status, diagnostics, and tenant rename.
- [Tenants](./tenants.md): `TenantMount` fields, the routes of each mount, the
  tenant-scoped dependencies, and the startup checks for mounts.
- [Default User Creation](./default_user_creation.md): creating the initial
  admin user.
- [Authentication Migration](./migration.md): one-time upgrade steps, including
  `auth.reclaim-linked-unverified` and the
  [Google sign-in fields removed from `AuthConfig`](./migration.md#removed-google-sign-in-fields).
- [Client Guide](./client_guide.md): what a browser client or a BFF sends and
  receives.
- [Feature Declaration Guide](../feature/feature_declaration_guide.md): how the
  auth router, task package, and models are registered when
  `config.auth.enable=True`.

Every setting is a field of `AuthConfig` in `src/fast_domain/auth/config.py`,
or of `TenantMount` or `GoogleSignupProfile` in
`src/fast_domain/auth/mounts.py`.

## Configuration And Validation

- `load_auth_runtime()` in `_config.py` returns the global auth config together
  with `exec_env`, or raises `RuntimeError` when `fast_domain.config` cannot be
  loaded. It never returns a default configuration.
- `AuthConfig.validate_production_safety()` is a thin wrapper over
  `collect_auth_config_issues()` in `validation.py`. That function returns
  `ConfigIssue` entries with a `category`, a `message`, and for some issues a
  `code`. The wrapper joins the messages into one `AuthProductionConfigError`.
  The security check package selects issues by `code` and `category` instead of
  matching message text.
- `configure_auth()` in `backend.py` runs the validation and then rebuilds the
  mount registry. `create_auth_router()` calls it, and
  `create_auth_test_client()` calls it after it has applied the settings of
  the test. `get_jwt_strategy()` and `CookieCSRFMiddleware` run on every
  request and do not run the validation again.
- `AuthConfig` is a plain dataclass, so assigning a field that no longer exists
  raises no error and has no effect. Besides the Google fields named in the
  migration guide, the removed fields are `backend` (replaced by
  `enable_bearer` and `enable_cookie`), `enable_rbac` and
  `require_email_verification` (both removed as unused), and
  `password_hash_scheme` (see
  [Password Hashing](./README.md#password-hashing)).

## Mounts

- `mounts.py` defines `GoogleSignupProfile`, `TenantMount`,
  `ResolvedAuthMount`, and the functions that resolve mounts from an
  `AuthConfig`. The `AuthConfig` methods of the same names delegate to those
  functions, and `fast_domain.auth.config` re-exports `GoogleSignupProfile` and
  `TenantMount`.
- `configure_auth()` builds one `AuthMount` for the default mount and one for
  every `config.auth.tenant_mounts` entry. An `AuthMount` holds the
  `ResolvedAuthMount` as `.settings` together with the dependency callables of
  that mount, and exposes the settings through read-only properties instead of
  copying them.
- `get_auth_mount(tenant=None)`, `iter_auth_mounts()`, and
  `find_auth_mount_for_path(path)` read that registry. `CookieCSRFMiddleware`
  uses the last two, so it does not resolve `config.auth` into mounts on every
  request.
- `get_current_active_user_for(tenant)` and
  `get_current_optional_user_for(tenant)` return one stable callable per
  tenant. The callable stays valid when `configure_auth()` rebuilds the
  registry later.
- `get_jwt_strategy(tenant=None)` caches one strategy per tenant and set of
  token settings. `configure_auth()` clears the cache.
- Only `backend.py` calls `set_cookie` and `delete_cookie` inside
  `fast_domain.auth`. Its helpers `apply_login_cookie`, `clear_auth_cookie`,
  `apply_csrf_cookie`, `clear_csrf_cookie`, `apply_login_device_cookie`, and
  `clear_login_device_cookie` take the mount and use its cookie names.

## Roles

- `ROLE_RANK` in `roles.py` is the only definition of the role hierarchy.
  `role_satisfies(user_role, required_role)` implements the threshold check.
  `User.has_role` and `StreamAuthUser.has_role` both call it after turning a
  `UserRole` argument into its string value.
- `is_admin_equivalent_role(role, default_admin_role)` lives in `roles.py`.
  `fast_domain.auth.normalization` keeps a wrapper of the same name for
  existing imports.

## User Manager

- `TenantScopedUserDatabase` in `manager.py` scopes `get`, `get_by_email`, and
  `create` to one tenant.
- `build_user_manager(user_db)` is the only place that constructs a
  `UserManager`.
- `get_user_db` reads `config.auth.tenant` on every call, so it follows a
  tenant name that was changed in the configuration.
- `get_user_manager` depends on `get_user_db` directly instead of going through
  `get_user_manager_for`. A test client that overrides `get_user_db` therefore
  still reaches it.

## Routes

- The route factories `create_login_router`, `create_csrf_router`,
  `create_register_router`, `create_profile_router`, and `create_google_router`
  receive an `AuthMount` and take mount-specific values such as the tenant, the
  cookie names, and the user manager from it.
- Password login and Google sign-in issue the session through
  `_issue_login_session` in `backend.py`. Both return the same body and set
  the auth cookie, the `X-CSRF-Token` header and the CSRF cookie in the same
  way. Only the login route sets the login-device cookie.
- The register route and the admin user-creation route answer the errors of
  a user creation with `400` through `map_user_create_errors` in
  `api/routes/_shared.py`. They differ in the detail for an account that
  already exists: `REGISTER_USER_ALREADY_EXISTS` and `USER_ALREADY_EXISTS`.

## Rate Limit Stores

- The store classes live in `rate_limit_store.py`. `rate_limit.py` imports
  every name in the `__all__` of that module and lists it in its own
  `__all__`, so existing imports of the stores from
  `fast_domain.auth.rate_limit` keep working.

## Signed Tokens

- The CSRF token and the login-device token have the same shape,
  `<payload>.<signature>`: the claims as compact JSON with sorted keys, and an
  HMAC-SHA256 signature over the encoded payload text, both as base64url text
  without padding. `_signed_token.py` signs and verifies this shape for both
  tokens (`sign_claims`, `verify_claims`). The module is internal to
  `fast_domain.auth`.
- `csrf.py` and `rate_limit.py` keep what differs between the two tokens: the
  signing key, the claims and the claim checks. Each of them also splits its
  token string into the two parts.
- `verify_claims` validates the text of both parts instead of filtering it.
  Non-ASCII text, whitespace, and any other character that is not base64 make
  the token invalid. It compares the decoded signature with the expected one
  in a single `hmac.compare_digest` call, whatever length the decoded
  signature has, and it parses the JSON payload only after the signature has
  matched.
- For any token text that is not valid, `validate_csrf_token` returns `False`
  and `validate_login_device_token` returns `None`. A malformed token does not
  raise. The errors that the two functions can still raise for a token text
  are errors of the configuration. The next two items list them.
- `validate_csrf_token` decides first what needs no key. It returns `False`
  before it reads the key for a missing token, a token without a `.`, a
  missing CSRF cookie, a token or CSRF cookie that is not ASCII, and a token
  that differs from the CSRF cookie. For every other token it reads the key
  before it decodes the token, so an error of the configuration is raised
  whether the token is well formed or not. The error is a `RuntimeError` when
  the configuration has neither `secret_key` nor `private_key`, and a
  `UnicodeEncodeError` when the key material cannot be encoded as UTF-8.
- `validate_login_device_token` derives its key after both parts of the token
  have decoded. Without `secret_key` and `private_key` it raises a
  `RuntimeError` only for such a token, and returns `None` for a token whose
  parts do not decode. With key material that cannot be encoded as UTF-8 it
  returns `None` for every token.
- A token is validated in the exact text in which it was issued, because a
  browser returns it unchanged. A change to `_signed_token.py` must keep that.

## Schemas

- `UserProfileFields`, `UserIdentityProfile`, and `RoleManagedUserResponse` are
  internal base schemas that keep the public response fields consistent.
  `ProfileResponse` extends `UserIdentityProfile`, and `MeResponse` and
  `ManagedUserRead` extend `RoleManagedUserResponse`.

## Operator Tasks

- `auth.status` and `auth.doctor` must not print `private_key`, `secret_key`,
  or the body of a PEM file. `auth.status` reports whether each key is set and
  a fingerprint of the public key.
- The tasks stay generic. A project passes its expected issuer and audience to
  `auth.doctor` with `--expected-issuer` and `--expected-audience`.
- `auth.doctor` reports `fail` in every environment and for every algorithm
  when `secret_key` is `None` or is `CHANGE_THIS_SECRET_KEY`.
