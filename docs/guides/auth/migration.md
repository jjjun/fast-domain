# Authentication Migration

This guide records the one-time steps that an existing deployment takes when
it upgrades across a change to `fast_domain.auth`. Each of the first three
sections is a historical note: it names the date and the issue of its change,
and a deployment that was set up after that date has nothing to do for it. The
[Authentication Guide](./README.md) describes the current behavior.

## Removing Unsafe Compatibility Defaults

Historical note: this change landed on 2026-07-25 (fast-domain#269).

The change removed the runtime JWT fallback secret and the default admin
password. Configure `config.auth.secret_key` for HS* JWT algorithms, or
`config.auth.private_key`, `config.auth.public_key`, and `config.auth.secret_key`
for RS* algorithms. RS* still requires `secret_key` in every environment: it
signs CSRF tokens, and the FastAPI Users manager base class requires it.

Authentication requires at least one enabled transport. Set
`config.auth.enable_bearer=True`, `config.auth.enable_cookie=True`, or both.

The change set these secure defaults:

- `config.auth.cookie_secure=True`
- `config.auth.allow_user_registration=False`
- `config.auth.login_rate_limit_enabled=True`
- `config.auth.default_admin_password=None`

Local HTTP test or development setups that use cookies must set
`config.auth.cookie_secure=False` explicitly. Non-interactive admin creation
must configure `config.auth.default_admin_password` or pass an explicit
password. `admin123` is rejected in every environment.

The sensitive built-in HTTP features require working authentication at
application assembly. They are listed under
[Related Security Settings](../production.md#related-security-settings) in the
Production Guide. Disable such a feature when authentication is intentionally
unavailable.

## Removed Google Sign-In Fields

Historical note: this change landed on 2026-09-05 (fast-domain#373).

`google_enable`, `google_allow_signup`, `google_allow_signup_in_production`,
and `google_signup_role` were removed from `AuthConfig`. Google sign-in is
mounted only from `config.auth.google_signup_profiles` and from the `google`
field of a `TenantMount`.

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

Historical note: this change landed on 2026-10-08 (fast-domain#504).

After upgrading across this change, run the CLI task once to find unverified
accounts that already have a Google link. The task covers every tenant by
default and prints only per-tenant counts and user ids during its default dry
run:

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

## Schema Revisions With Upgrade Hazards

The normal alembic upgrade of the project applies every auth revision (see the
[migrations guide](../migrations.md)). This section lists only the auth
revisions that can stop an upgrade or a downgrade with an error, or that leave
something for operators or signed-in users to do. The three revisions below
follow one another directly, in this order. The later auth revision
`ab3d5f7b9c10` only creates the `auth_user_capabilities` table and needs no
operator action, so it has no entry here.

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
