"""Login and logout routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2PasswordRequestForm
from repom.database import get_async_db_session
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.auth._config import load_auth_runtime
from fast_domain.auth.backend import (
    AuthMount,
    apply_csrf_cookie,
    apply_login_cookie,
    apply_login_device_cookie,
    clear_auth_cookie,
    clear_csrf_cookie,
    get_jwt_strategy,
)
from fast_domain.auth.csrf import (
    CSRF_HEADER_NAME,
    issue_csrf_token,
    validate_cookie_login_origin,
)
from fast_domain.auth.jwt import FastDomainJWTStrategy, get_token_expiration_metadata
from fast_domain.auth.models import User, revoke_user_tokens
from fast_domain.auth.rate_limit import (
    build_login_rate_limit_subject,
    build_rate_limit_response,
    issue_login_device_token,
    record_login_success,
    reserve_login_attempt,
    validate_login_device_token,
)
from fast_domain.auth.schemas import (
    ErrorResponse,
    LogoutResponse,
    RateLimitErrorResponse,
    TokenResponse,
)


def create_login_router(mount: AuthMount) -> APIRouter:
    """Create login and logout routes for one auth mount."""
    router = APIRouter()

    if mount.allow_password_login:
        @router.post(
            "/login",
            dependencies=[Depends(validate_cookie_login_origin)],
            response_model=TokenResponse,
            status_code=status.HTTP_200_OK,
            responses={
                400: {"model": ErrorResponse, "description": "Invalid credentials"},
                429: {
                    "model": RateLimitErrorResponse,
                    "description": "Too many failed login attempts",
                },
            },
            summary="Login",
            description="Returns a bearer token and optionally sets an auth cookie.",
        )
        async def login(
            request: Request,
            response: Response,
            form_data: OAuth2PasswordRequestForm = Depends(),
            user_manager=Depends(mount.get_user_manager),
        ) -> TokenResponse | JSONResponse:
            auth_config = load_auth_runtime().auth
            rate_limit_subject = build_login_rate_limit_subject(
                request,
                form_data.username,
                auth_config,
                mount.tenant,
            )
            device_nonce_hash = validate_login_device_token(
                request.cookies.get(mount.login_device_cookie_name),
                rate_limit_subject,
                auth_config,
                mount.tenant,
            )
            # The attempt is reserved before verification and stays counted as
            # a failure unless the login succeeds.
            rate_limit_decision = await reserve_login_attempt(
                rate_limit_subject,
                auth_config,
                device_nonce_hash=device_nonce_hash,
            )
            if rate_limit_decision is not None:
                return build_rate_limit_response(rate_limit_decision, auth_config)

            user = await user_manager.authenticate(form_data)
            if user is None or not user.is_active:
                raise HTTPException(status_code=400, detail="LOGIN_BAD_CREDENTIALS")

            await record_login_success(
                rate_limit_subject,
                auth_config,
                device_nonce_hash=device_nonce_hash,
            )
            device_token = issue_login_device_token(rate_limit_subject, auth_config, mount.tenant)
            if device_token is not None:
                apply_login_device_cookie(response, device_token, mount)
            strategy = get_jwt_strategy(mount.tenant)
            if isinstance(strategy, FastDomainJWTStrategy):
                token, expiration_metadata = await strategy.write_token_with_metadata(user)
            else:
                token = await strategy.write_token(user)
                expiration_metadata = get_token_expiration_metadata(token)
            apply_login_cookie(response, token, mount)
            csrf_token = issue_csrf_token(token) if auth_config.enable_cookie else None
            if csrf_token:
                response.headers[CSRF_HEADER_NAME] = csrf_token
                apply_csrf_cookie(response, csrf_token, mount)

            return TokenResponse(
                access_token=token,
                token_type="bearer",
                csrf_token=csrf_token,
                **expiration_metadata,
            )

    @router.post(
        "/logout",
        response_model=LogoutResponse,
        status_code=status.HTTP_200_OK,
        summary="Logout",
        description="Clears the auth cookie when cookie auth is enabled.",
    )
    async def logout(response: Response) -> LogoutResponse:
        clear_auth_cookie(response, mount)
        clear_csrf_cookie(response, mount)

        return LogoutResponse(success=True, message="Successfully logged out")

    @router.post(
        "/logout-all",
        response_model=LogoutResponse,
        status_code=status.HTTP_200_OK,
        responses={401: {"model": ErrorResponse, "description": "Not authenticated"}},
        summary="Logout everywhere",
        description="Revokes every access token for the authenticated user and clears auth cookies.",
    )
    async def logout_all(
        response: Response,
        user: User = Depends(mount.current_active_user),
        session: AsyncSession = Depends(get_async_db_session),
    ) -> LogoutResponse:
        revoke_user_tokens(user)
        session.add(user)
        await session.commit()
        clear_auth_cookie(response, mount)
        clear_csrf_cookie(response, mount)

        return LogoutResponse(success=True, message="Successfully logged out everywhere")

    return router


__all__ = ["create_login_router"]
