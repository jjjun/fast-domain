# Default Admin User Creation

fast-domain provides the Invoke task `auth.create-admin` as the supported path
for creating an initial admin user.

## Command

```bash
uv run invoke auth.create-admin
```

The task reads these settings:

- `config.auth.default_admin_email`
- `config.auth.default_admin_password`
- `config.auth.default_admin_role`

The task creates the admin in `config.auth.tenant` (default `"default"`).
`admin` (or any role equal to `config.auth.default_admin_role`, which this
task always uses) is a platform role restricted to that tenant, so
`--tenant` must name the same tenant as `config.auth.tenant`; any other
value raises `ADMIN_ROLE_REQUIRES_DEFAULT_TENANT`:

```bash
uv run invoke auth.create-admin --tenant acme  # fails unless config.auth.tenant == "acme"
```

If an account with the configured email already exists in the configured
tenant, the task reports that creation was skipped and exits successfully.
This makes repeated runs safe; other validation errors still fail with a
nonzero exit status and report their actual error.

## Required Auth Settings

`config.auth.enable` must be `True`.

For HS* JWT algorithms, `config.auth.secret_key` must be at least 32 UTF-8
bytes long. Auth validation rejects a shorter secret in every environment, so
the task fails before it creates the account. Use a random value and keep it
stable across restarts.

```python
import os

def hook_config(config):
    config.auth.enable = True
    config.auth.secret_key = os.environ["FAST_DOMAIN_AUTH_SECRET_KEY"]
    return config
```

## Production Safety

Before creating the account, the task runs the full
`config.auth.validate_production_safety()` check in every environment. It
validates the applicable auth configuration, including at least one enabled
authentication transport, a positive CSRF token TTL, unique tenant mounts,
cookie settings, roles for registration-enabled mounts, Google signup profiles,
and production-specific requirements. The task also validates the admin
password; the built-in `admin123` value is rejected in every environment. See
the [Authentication Guide's Production Safety Checks](./README.md#production-safety-checks)
for the auth requirements.

Recommended production setup:

```python
import os

def hook_config(config):
    config.exec_env = "production"
    config.auth.enable = True
    config.auth.secret_key = os.environ["FAST_DOMAIN_AUTH_SECRET_KEY"]
    config.auth.cookie_secure = True
    config.auth.allow_user_registration = False
    config.auth.default_admin_email = "admin@example.com"
    config.auth.default_admin_password = os.environ["FAST_DOMAIN_INITIAL_ADMIN_PASSWORD"]
    config.auth.default_admin_role = "admin"
    return config
```

## Direct Call

Tests and one-off scripts can call the helper directly:

```python
from fast_domain.auth.scripts.create_admin import create_admin_user

create_admin_user(
    email="admin@example.com",
    password="strong-password",
    role="admin",
    tenant="default",  # optional; must equal config.auth.tenant for admin roles
)
```

For tests, pass `session=db_test`:

```python
def test_create_admin(db_test, test_config):
    test_config.auth.enable = True
    test_config.auth.secret_key = "test-secret-key-for-testing-only-32-bytes"

    create_admin_user(
        email="test-admin@example.com",
        password="testpass123",
        role="admin",
        session=db_test,
    )
```

## Interactive Script

`python -m fast_domain.auth.scripts.create_admin` runs the same creation path
interactively, prompting for `--email` / `--password` when they are omitted:

```bash
uv run python -m fast_domain.auth.scripts.create_admin --tenant acme --role editor
```

Flags:

- `--email`: prompted when omitted.
- `--password`: prompted (via `getpass`, with confirmation) when omitted.
- `--display-name`: optional display name.
- `--tenant`: defaults to `config.auth.tenant`.
- `--role`: defaults to `config.auth.default_admin_role`.

This is also reachable through `uv run invoke create-admin`, which forwards
only `--email` / `--password` / `--display-name` (not `--tenant` / `--role`);
see [the invoke guide](../invoke/README.md#operator-tasks) for the full operator
task list. `create-admin` and `auth.create-admin` both belong to the auth task
package (`fast_domain.auth.tasks`), so `invoke` offers them when
`config.auth.enable` is `True`.

## Implementation Locations

- Script: `src/fast_domain/auth/scripts/create_admin.py`
- Invoke task: `src/fast_domain/auth/tasks/auth.py`
- Public task name: `auth.create-admin`
- Interactive invoke task: `src/fast_domain/auth/tasks/ops.py`, re-exported by
  `src/fast_domain/auth/tasks/__init__.py` as the root-level command
  `create-admin`

## Related Documents

- [Authentication Guide](./README.md)
- [Implementation Check](./implementation_check.md)
- [Testing Guide](../testing/README.md)
