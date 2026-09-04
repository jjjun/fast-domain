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

## Required Auth Settings

`config.auth.enable` must be `True`.

```python
def hook_config(config):
    config.auth.enable = True
    config.auth.secret_key = "your-secret-key"
    return config
```

## Production Safety

When `config.exec_env` is `prod` or `production`, the task refuses unsafe
defaults.

Production requirements:

- `config.auth.secret_key` must be set
- if cookie auth is enabled, `config.auth.cookie_secure=True`
- if public registration is enabled, also set
  `config.auth.allow_user_registration_in_production=True`
- `config.auth.default_admin_password` must not be `admin123`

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

## Implementation Locations

- Script: `src/fast_domain/auth/scripts/create_admin.py`
- Invoke task: `src/fast_domain/auth/tasks/auth.py`
- Public task name: `auth.create-admin`

## Related Documents

- [Authentication Guide](./README.md)
- [Implementation Check](./implementation_check.md)
- [Testing Guide](../testing/README.md)
