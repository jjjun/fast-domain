"""FastAPI exception handler helpers for fast-domain service exceptions."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Request
from repom import NulByteError
from starlette.middleware.exceptions import ExceptionMiddleware
from starlette.responses import JSONResponse

from fast_domain.exceptions import (
    ConflictError,
    DuplicateResourceError,
    ExternalAPIPaymentRequiredError,
    PermissionDeniedError,
    ResourceNotFoundError,
    ServiceUnavailableError,
    ValidationError,
)

DEFAULT_EXCEPTION_STATUS_CODES: dict[type[Exception], int] = {
    ResourceNotFoundError: 404,
    PermissionDeniedError: 403,
    ConflictError: 409,
    DuplicateResourceError: 409,
    ValidationError: 422,
    NulByteError: 422,
    ExternalAPIPaymentRequiredError: 402,
    ServiceUnavailableError: 503,
}

DEFAULT_EXCEPTION_MESSAGES: dict[type[Exception], str] = {
    NulByteError: "Request contains a NUL (0x00) byte that cannot be stored",
}

ExceptionHandler = Callable[[Request, Exception], Awaitable[JSONResponse]]


def merge_exception_status_codes(
    status_codes: Mapping[type[Exception], int] | None = None,
    *,
    include_default: bool = True,
) -> dict[type[Exception], int]:
    merged: dict[type[Exception], int] = {}
    if include_default:
        merged.update(DEFAULT_EXCEPTION_STATUS_CODES)
    if status_codes:
        merged.update(status_codes)
    return merged


def merge_exception_messages(
    messages: Mapping[type[Exception], str] | None = None,
    *,
    include_default: bool = True,
) -> dict[type[Exception], str]:
    merged: dict[type[Exception], str] = {}
    if include_default:
        merged.update(DEFAULT_EXCEPTION_MESSAGES)
    if messages:
        merged.update(messages)
    return merged


def build_exception_handler(
    status_codes: Mapping[type[Exception], int] | None = None,
    messages: Mapping[type[Exception], str] | None = None,
    *,
    include_default: bool = True,
) -> ExceptionHandler:
    resolved_status_codes = merge_exception_status_codes(
        status_codes,
        include_default=include_default,
    )
    resolved_messages = merge_exception_messages(
        messages,
        include_default=include_default,
    )

    async def handler(request: Request, exc: Exception) -> JSONResponse:
        status_code = next(
            (
                resolved_status_codes[exception_type]
                for exception_type in type(exc).__mro__
                if exception_type in resolved_status_codes
            ),
            500,
        )
        message = next(
            (
                resolved_messages[exception_type]
                for exception_type in type(exc).__mro__
                if exception_type in resolved_messages
            ),
            str(exc),
        )
        capture = getattr(request.app.state, "errorlog_capture", None)
        if capture is not None:
            capture.capture_handled_exception(request, exc, status_code)
        return JSONResponse(
            status_code=status_code,
            content={"detail": message},
        )

    handler.status_codes = resolved_status_codes  # type: ignore[attr-defined]
    handler.messages = resolved_messages  # type: ignore[attr-defined]
    return handler


def register_exception_handlers(
    app: Any,
    status_codes: Mapping[type[Exception], int] | None = None,
    messages: Mapping[type[Exception], str] | None = None,
    *,
    include_default: bool = True,
) -> None:
    resolved_status_codes = merge_exception_status_codes(
        status_codes,
        include_default=include_default,
    )
    resolved_messages = merge_exception_messages(
        messages,
        include_default=include_default,
    )
    handler = build_exception_handler(
        resolved_status_codes,
        resolved_messages,
        include_default=False,
    )
    for exception_type in resolved_status_codes:
        app.add_exception_handler(exception_type, handler)
    _sync_exception_middleware_handlers(app, resolved_status_codes, handler)


def exception_handlers_lifespan(
    status_codes: Mapping[type[Exception], int] | None = None,
    messages: Mapping[type[Exception], str] | None = None,
    *,
    include_default: bool = True,
) -> Callable[..., Any]:
    @asynccontextmanager
    async def lifespan(app: Any):
        register_exception_handlers(
            app,
            status_codes,
            messages,
            include_default=include_default,
        )
        yield

    return lifespan


def _sync_exception_middleware_handlers(
    app: Any,
    status_codes: Mapping[type[Exception], int],
    handler: ExceptionHandler,
) -> None:
    middleware = getattr(app, "middleware_stack", None)
    while middleware is not None:
        if isinstance(middleware, ExceptionMiddleware):
            for exception_type in status_codes:
                middleware.add_exception_handler(exception_type, handler)
            return
        middleware = getattr(middleware, "app", None)
