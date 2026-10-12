"""ASGI middleware for cookie-authenticated CSRF protection."""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from fast_domain.auth._config import load_auth_runtime
from fast_domain.auth.backend import (
    apply_csrf_cookie,
    find_auth_mount_for_path,
    iter_auth_mounts,
)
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
        auth_config = load_auth_runtime().auth
        mount = find_auth_mount_for_path(request.url.path)
        cookie_token = request.cookies.get(mount.cookie_name) if mount is not None else None
        if cookie_token is not None:
            candidates = [(mount, cookie_token)]
        else:
            # Path resolution didn't pin a mount with a cookie on the request
            # (either no mount owns this path, or the resolved mount's own
            # cookie is absent): fall back to every mount whose cookie is
            # present, since BaseHTTPMiddleware runs before dependency
            # resolution and cannot know which mount will actually
            # authenticate the request.
            candidates = [
                (candidate_mount, candidate_token)
                for candidate_mount in iter_auth_mounts()
                if (candidate_token := request.cookies.get(candidate_mount.cookie_name)) is not None
            ]

        protected_request = (
            auth_config.enable
            and auth_config.enable_cookie
            and auth_config.csrf_enabled
            and request.method not in _SAFE_METHODS
            and bool(candidates)
        )
        if not protected_request:
            return await call_next(request)

        if not validate_request_origin(request):
            return JSONResponse(status_code=403, content={"detail": "CSRF origin validation failed"})

        csrf_header = request.headers.get(CSRF_HEADER_NAME)
        matched = None
        for candidate_mount, candidate_token in candidates:
            if validate_csrf_token(
                csrf_header,
                candidate_token,
                request.cookies.get(candidate_mount.csrf_cookie_name),
            ):
                matched = (candidate_mount, candidate_token)
                break
        if matched is None:
            return JSONResponse(status_code=403, content={"detail": "CSRF token validation failed"})
        mount, cookie_token = matched

        response = await call_next(request)
        clears_auth_cookies = request.url.path in {
            mount.logout_endpoint,
            mount.logout_all_endpoint,
        } or (
            mount.allow_self_deletion
            and request.method == "DELETE"
            and request.url.path == mount.settings.me_endpoint
        )
        if not clears_auth_cookies:
            csrf_token = issue_csrf_token(cookie_token)
            response.headers[CSRF_HEADER_NAME] = csrf_token
            apply_csrf_cookie(response, csrf_token, mount)
        return response
