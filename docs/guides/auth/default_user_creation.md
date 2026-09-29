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

```python
def hook_config(config):
    config.auth.enable = True
    config.auth.secret_key = "your-secret-key"
    return config
```

## Production Safety

The task refuses unsafe defaults. Two checks apply in every environment, not
only production:

- `config.auth.secret_key` must be set and must not be `CHANGE_THIS_SECRET_KEY`
  (RS* algorithms also need `config.auth.private_key` and
  `config.auth.public_key`, and still need `secret_key`)
- `config.auth.default_admin_password` must not be `admin123`

When `config.exec_env` is `prod` or `production`, the task additionally
requires:

- if cookie auth is enabled, `config.auth.cookie_secure=True`
- if public registration is enabled, also set
  `config.auth.allow_user_registration_in_production=True`

Recommended production setup:

```python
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
    test_config.auth.secret_key = "test-secret-key"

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
see [the invoke guide](../invoke/README.md) for the full operator task list.

## Implementation Locations

- Script: `src/fast_domain/auth/scripts/create_admin.py`
- Invoke task: `src/fast_domain/auth/tasks/auth.py`
- Public task name: `auth.create-admin`

## Related Documents

- [Authentication Guide](./README.md)
- [Implementation Check](./implementation_check.md)
- [Testing Guide](../testing/README.md)
