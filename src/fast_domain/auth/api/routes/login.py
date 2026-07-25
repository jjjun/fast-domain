"""Login and logout routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2PasswordRequestForm

from fast_domain.auth._config import load_auth_config_or_default
from fast_domain.auth.backend import (
    apply_login_cookie,
    clear_auth_cookie,
    get_jwt_strategy,
)
from fast_domain.auth.csrf import CSRF_HEADER_NAME, issue_csrf_token
from fast_domain.auth.jwt import FastDomainJWTStrategy, get_token_expiration_metadata
from fast_domain.auth.manager import get_user_manager
from fast_domain.auth.rate_limit import (
    build_login_rate_limit_subject,
    check_login_rate_limit,
    record_login_failure,
    record_login_success,
)
from fast_domain.auth.schemas import (
    ErrorResponse,
    LogoutResponse,
    RateLimitErrorResponse,
    TokenResponse,
)


def create_login_router() -> APIRouter:
    """Create login and logout routes."""
    router = APIRouter()

    @router.post(
        "/login",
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
        user_manager=Depends(get_user_manager),
    ) -> TokenResponse | JSONResponse:
        auth_config = load_auth_config_or_default().auth
        rate_limit_subject = build_login_rate_limit_subject(
            request,
            form_data.username,
            auth_config,
        )
        rate_limit_decision = await check_login_rate_limit(
            rate_limit_subject,
            auth_config,
        )
        if rate_limit_decision is not None:
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                headers={"Retry-After": str(rate_limit_decision.retry_after)},
                content={
                    "detail": auth_config.login_rate_limit_detail,
                    "retry_after": rate_limit_decision.retry_after,
                },
            )

        user = await user_manager.authenticate(form_data)
        if user is None or not user.is_active:
            await record_login_failure(rate_limit_subject, auth_config)
            raise HTTPException(status_code=400, detail="LOGIN_BAD_CREDENTIALS")

        await record_login_success(rate_limit_subject, auth_config)
        strategy = get_jwt_strategy()
        if isinstance(strategy, FastDomainJWTStrategy):
            token, expiration_metadata = await strategy.write_token_with_metadata(user)
        else:
            token = await strategy.write_token(user)
            expiration_metadata = get_token_expiration_metadata(token)
        apply_login_cookie(response, token)
        csrf_token = issue_csrf_token(token) if auth_config.enable_cookie else None
        if csrf_token:
            response.headers[CSRF_HEADER_NAME] = csrf_token
            response.set_cookie(
                key=auth_config.csrf_cookie_name,
                value=csrf_token,
                max_age=auth_config.csrf_token_ttl_seconds,
                httponly=False,
                secure=auth_config.cookie_secure,
                samesite=auth_config.cookie_samesite,
            )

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
        auth_config = load_auth_config_or_default().auth
        clear_auth_cookie(response)
        response.delete_cookie(
            key=auth_config.csrf_cookie_name,
            httponly=False,
            secure=auth_config.cookie_secure,
            samesite=auth_config.cookie_samesite,
        )

        return LogoutResponse(success=True, message="Successfully logged out")

    return router


__all__ = ["create_login_router"]
