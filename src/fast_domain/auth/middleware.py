"""ASGI middleware for cookie-authenticated CSRF protection."""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from fast_domain.auth._config import load_auth_config_or_default
from fast_domain.auth.backend import find_auth_mount_for_path, iter_auth_mounts
from fast_domain.auth.csrf import (
    CSRF_HEADER_NAME,
    issue_csrf_token,
    validate_csrf_token,
    validate_request_origin,
)

_SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}


class CookieCSRFMiddleware(BaseHTTPMiddleware):
    """Protect unsafe cookie-authenticated requests with origin and CSRF checks."""

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        auth_config = load_auth_config_or_default().auth
        mount = find_auth_mount_for_path(request.url.path)
        if mount is not None:
            cookie_token = request.cookies.get(mount.cookie_name)
        else:
            cookie_token = None
            for candidate_mount in iter_auth_mounts():
                candidate_token = request.cookies.get(candidate_mount.cookie_name)
                if candidate_token is not None:
                    mount = candidate_mount
                    cookie_token = candidate_token
                    break

        bearer_token = request.headers.get("authorization", "").lower().startswith("bearer ")
        protected_request = (
            auth_config.enable
            and auth_config.enable_cookie
            and auth_config.csrf_enabled
            and request.method not in _SAFE_METHODS
            and cookie_token is not None
            and not bearer_token
        )
        if not protected_request:
            return await call_next(request)

        if not validate_request_origin(request):
            return JSONResponse(status_code=403, content={"detail": "CSRF origin validation failed"})
        if not validate_csrf_token(
            request.headers.get(CSRF_HEADER_NAME),
            cookie_token,
            request.cookies.get(mount.csrf_cookie_name),
        ):
            return JSONResponse(status_code=403, content={"detail": "CSRF token validation failed"})

        response = await call_next(request)
        if request.url.path != mount.logout_endpoint:
            csrf_token = issue_csrf_token(cookie_token)
            response.headers[CSRF_HEADER_NAME] = csrf_token
            response.set_cookie(
                key=mount.csrf_cookie_name,
                value=csrf_token,
                max_age=auth_config.csrf_token_ttl_seconds,
                httponly=False,
                secure=auth_config.cookie_secure,
                samesite=auth_config.cookie_samesite,
            )
        return response
