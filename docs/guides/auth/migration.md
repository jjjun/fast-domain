# Authentication Migration

## Removing Unsafe Compatibility Defaults

This release removes the runtime JWT fallback secret and the default admin
password. Configure `config.auth.secret_key` for HS* JWT algorithms, or
`config.auth.private_key`, `config.auth.public_key`, and `config.auth.secret_key`
for RS* algorithms. RS* still requires `secret_key` in every environment: it
signs CSRF tokens, and the FastAPI Users manager base class requires it.

Authentication now requires at least one enabled transport. Set
`config.auth.enable_bearer=True`, `config.auth.enable_cookie=True`, or both.

The secure defaults changed:

- `config.auth.cookie_secure=True`
- `config.auth.allow_user_registration=False`
- `config.auth.login_rate_limit_enabled=True`
- `config.auth.default_admin_password=None`

Local HTTP test or development setups that use cookies must set
`config.auth.cookie_secure=False` explicitly. Non-interactive admin creation
must configure `config.auth.default_admin_password` or pass an explicit
password. `admin123` is rejected in every environment.

AI MCP, task administration, and error-log tools now require working auth at
application assembly. Disable the feature when authentication is intentionally
unavailable.

## Removed Google Sign-In Fields

`google_enable`, `google_allow_signup`, `google_allow_signup_in_production`,
and `google_signup_role` were removed from `AuthConfig`. Google sign-in is now
mounted only from `config.auth.google_signup_profiles`.

`AuthConfig` is a plain dataclass, so assigning a removed field in
`config_hook.py` still succeeds and raises no error, but no Google route is
mounted. Replace the four fields with a `GoogleSignupProfile` at the path the
legacy mount used:

```python
from fast_domain.auth.config import GoogleSignupProfile


def hook_config(config):
    config.auth.google_signup_profiles = [
        GoogleSignupProfile(
            path=f"{config.auth.base_path}/google/id-token",
            allow_signup=True,
            signup_role="visitor",
            allow_signup_in_production=True,
        ),
    ]
    return config
```

The mapping is `google_enable` to the presence of the profile,
`google_allow_signup` to `allow_signup`, `google_allow_signup_in_production` to
`allow_signup_in_production`, and `google_signup_role` to `signup_role`. Tests
can call `fast_domain.testing.default_google_profile(**overrides)`, which
returns the same default-tenant profile. See the
[Authentication Guide](./README.md#google-sign-in) for the profile fields.

## Reclaiming Legacy Google-Linked Accounts

After deploying this release, run the CLI task to find unverified accounts
that already have a Google link. The task covers every tenant by default and
prints only per-tenant counts and user ids during its default dry run:

```bash
uv run invoke auth.reclaim-linked-unverified
```

Review the counts and ids, then explicitly apply the reclaim:

```bash
uv run invoke auth.reclaim-linked-unverified --apply
```

To limit either command to one tenant, add `--tenant <tenant>`. There is no
automatic data migration for this cleanup. Reclaimed users lose password
login, while their existing Google link continues to provide Google login.
An operator can restore password login with `reset_user_password()`.

Expect the counts to include accounts that operators created through
`POST /auth/admin/users` and whose owners later signed in with Google. Those
accounts start unverified, so they qualify, and reclaiming them is intended:
the admin-set password was never proof that the owner controls the email.

## Schema Migrations

These auth revisions chain in this order and are applied by the normal alembic
upgrade of the project (see the [migrations guide](../migrations.md)).

### `x8d0f2a4c6b9`: tenant column

Adds `tenant` to `auth_users` and `auth_oauth_accounts`, backfilled with the
literal `"default"`. Email uniqueness on `auth_users` changes from `email` to
`(tenant, email)`, and Google link uniqueness changes from `(provider,
subject)` to `(tenant, provider, subject)`. A deployment that renames
`config.auth.tenant` afterward must run `auth.rename-tenant` to update its
existing rows (see [Tenants](./tenants.md#renaming-the-default-tenant)).
Downgrading raises `RuntimeError` when the same email exists in more than one
tenant.

### `y9e1c3a5f7b0`: email lowercasing

Lowercases `email` in `auth_users` and `auth_oauth_accounts`. The upgrade
aborts with a `RuntimeError` naming the tenant and the lowercased email when a
tenant has two accounts whose emails differ only in case. Nothing is changed in
that case. Rename or remove the colliding accounts first, then rerun the
upgrade. Find them with:

```sql
SELECT tenant, lower(email), COUNT(*) FROM auth_users
GROUP BY tenant, lower(email) HAVING COUNT(*) > 1;
```

### `z1b3d5f7a9c2`: token_version

Adds a random per-row `token_version` to `auth_users` and stops SQLite from
reusing deleted row ids. Every access token issued before the upgrade lacks the
matching claim, so applying it signs every user out and they must log in
again. Plan the upgrade for a time when that is acceptable. See "Default token
claims" in the [Authentication Guide](./README.md#access-token-contract).
