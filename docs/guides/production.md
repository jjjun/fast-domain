# Production Guide

This guide summarizes production-facing defaults that should be reviewed before
deploying a package that uses fast-domain.

## Uvicorn Entrypoint

`poetry run server` uses `fast_domain.run:main`.

- `config.exec_env == "dev"` enables uvicorn reload.
- Any other `config.exec_env` value, including `prod` and `production`, disables uvicorn reload.
- The server binds to `0.0.0.0` and uses `config.server_port`.

For production, set `EXEC_ENV=prod` or set `config.exec_env = "production"` in
the consumer project's `CONFIG_HOOK`.

## Docs And OpenAPI Exposure

The default app keeps development-friendly docs endpoints enabled:

- `config.docs_url = "/docs"`
- `config.redoc_url = "/redoc"`
- `config.openapi_url = "/openapi.json"`

Disable them in production when the schema should not be publicly exposed:

```python
def hook_config(config):
    config.exec_env = "production"
    config.docs_url = None
    config.redoc_url = None
    config.openapi_url = None
    return config
```

If a consumer project needs OpenAPI for internal tooling, expose it behind the
project's own authentication, network policy, or gateway policy rather than
relying on the framework default route as a public endpoint.

## CORS

The default CORS origins are local development origins:

```python
[
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]
```

Set production origins explicitly:

```python
def hook_config(config):
    config.cors_allow_origins = ["https://app.example.com"]
    config.cors_allow_credentials = True
    return config
```

Avoid wildcard origins when credentials are enabled.

## Related Security Settings

For authenticated deployments, also review:

- `config.auth.secret_key`
- `config.auth.cookie_secure`
- `config.auth.allow_user_registration`
- `config.auth.allow_user_registration_in_production`

See [Auth Guide](./auth/README.md) for the production auth baseline.

## Dependency Audit

Run [Dependency Audit Guide](./dependency_audit.md) before release and against
the final deployment image.
