# Exception Handler Guide

`fast_domain.exception_handlers` provides reusable FastAPI handlers for
`fast_domain.exceptions.ServiceError` subclasses and project-specific exception
classes.

## Status Mapping

Default mappings:

| Exception | Status |
|-----------|--------|
| `ResourceNotFoundError` | `404` |
| `PermissionDeniedError` | `403` |
| `ConflictError` | `409` |
| `DuplicateResourceError` | `409` |
| `ValidationError` | `422` |
| `ExternalAPIPaymentRequiredError` | `402` |

Project code can pass additional mappings to `register_exception_handlers()` or
`exception_handlers_lifespan()`.

## Message Contract

The default JSON response is:

```json
{"detail": "<exception message>"}
```

Only raise registered service exceptions with messages that are safe to return
to API clients. Do not include internal filesystem paths, secrets, SQL details,
raw provider responses, or other operator-only diagnostics in `str(exc)`.
Log internal details separately and raise a concise user-facing message.

## Registration

Prefer registering handlers before serving requests:

```python
from fastapi import FastAPI
from fast_domain.exception_handlers import register_exception_handlers

app = FastAPI()
register_exception_handlers(app)
```

`exception_handlers_lifespan()` is available when a project wants startup-time
registration. The implementation does not reset `app.middleware_stack`; when
registration happens after FastAPI has already built the middleware stack, it
updates the existing `ExceptionMiddleware` handler table in place.
