# Authentication Migration

## Removing Unsafe Compatibility Defaults

This release removes the runtime JWT fallback secret and the default admin
password. Configure `config.auth.secret_key` for HS* JWT algorithms, or both
`config.auth.private_key` and `config.auth.public_key` for RS* algorithms.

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
