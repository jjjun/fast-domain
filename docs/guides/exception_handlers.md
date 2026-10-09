# Exception Handler Guide

`fast_domain.exception_handlers` provides reusable FastAPI handlers for
`fast_domain.exceptions.ServiceError` subclasses, repom's `NulByteError` (which
is not a `ServiceError`), and project-specific exception classes.

## Status Mapping

Default mappings:

| Exception | Status |
|-----------|--------|
| `ResourceNotFoundError` | `404` |
| `PermissionDeniedError` | `403` |
| `ConflictError` | `409` |
| `DuplicateResourceError` | `409` |
| `ValidationError` | `422` |
| `NulByteError` | `422` |
| `ExternalAPIPaymentRequiredError` | `402` |
| `ServiceUnavailableError` | `503` |

`ServiceUnavailableError` marks a required dependency being unavailable (for
example a disabled task-queue integration or a failed enqueue call).

Project code can pass additional mappings to `register_exception_handlers()` or
`exception_handlers_lifespan()`.

### IntegrityError conflicts

Use `fast_domain.exceptions.is_unique_violation(exc)` to determine whether an
`IntegrityError` should be mapped to a `409` conflict. Other `IntegrityError`
cases, such as NOT NULL and foreign-key violations, should propagate.

## Message Contract

The default JSON response is:

```json
{"detail": "<exception message>"}
```

Only raise registered service exceptions with messages that are safe to return
to API clients. Do not include internal filesystem paths, secrets, SQL details,
raw provider responses, or other operator-only diagnostics in `str(exc)`.
Log internal details separately and raise a concise user-facing message.
`NulByteError` is an exception to the default `str(exc)` response: an unwrapped
`NulByteError` reaching the registered handler returns a static public message.
This prevents its table and column details from being returned to the API
client. The handler passes the mapped `422` to error logging, but
`capture_handled_exception` skips anything below `500`, so the error log never
records a `NulByteError` response (or any other handled `4xx`). Only handled
exceptions mapped to `500` or above, such as `ServiceUnavailableError`, are
captured.
This guarantee applies only to an unwrapped `NulByteError` that reaches the
registered handler. Catching `ValueError` around session work and re-raising it
with `str(exc)` defeats this type-keyed message table, because the handler
selects the sanitized message from the exception type. Preserve `NulByteError`
unchanged in those wrappers, including `asset_create_service.py`.
If a route catches `NulByteError` and continues using the same session, it must roll back before further database work.
A commit that runs in dependency teardown, such as `get_async_db_transaction`, raises after the response has started, so Starlette reports `RuntimeError: Caught handled exception, but response already started` and no 422 is produced. Route authors who need the mapped status must commit inside the handler.

The assets API has an additional mapper in `assets/api/common.py`. It preserves
messages for mapped validation, not-found, duplicate, file-service, and
fast-domain-authored `ValueError` cases. Unexpected `ServiceError` instances
return the fixed detail `Internal asset service error`; service wrappers log
the original exception and chain it as the cause.

## Registration

The stock application does not register these handlers. Neither `create_app()`
nor `fast_domain:app` calls `register_exception_handlers()`, and nothing under
`src/` calls it except `exception_handlers_lifespan()`. Unless the project
registers them, an unhandled `ServiceError` (or `NulByteError`) becomes a `500`
response.

For the stock `fast_domain:app`, register them through a `lifecycle_hooks`
entry that wraps `exception_handlers_lifespan()`:

```python
# src/your_project/lifespan.py
from fast_domain.exception_handlers import exception_handlers_lifespan

# Pass status_codes / messages here to add project-specific mappings.
exception_handlers = exception_handlers_lifespan()
```

```python
# src/your_project/config_hook.py
def hook_config(config):
    if config.package_name == 'fast_domain':
        config.lifecycle_hooks = [
            'your_project.lifespan:exception_handlers',
        ]
    return config
```

See the [Lifecycle Hooks Guide](./lifecycle_hooks_guide.md) for the hook
contract.

When you build the app yourself, prefer registering handlers before serving
requests:

```python
from fastapi import FastAPI
from fast_domain.exception_handlers import register_exception_handlers

app = FastAPI()
register_exception_handlers(app)
```

`messages` is an optional body-shaping mapping for exceptions already routed by
`status_codes`; it does not register a handler on its own. Both mappings include
their default entries unless `include_default=False` is passed.

`exception_handlers_lifespan()` is available when a project wants startup-time
registration. The implementation does not reset `app.middleware_stack`; when
registration happens after FastAPI has already built the middleware stack, it
updates the existing `ExceptionMiddleware` handler table in place.
