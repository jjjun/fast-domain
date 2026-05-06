"""Login and logout routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.security import OAuth2PasswordRequestForm

from fast_domain.auth.backend import apply_login_cookie, clear_auth_cookie, get_jwt_strategy
from fast_domain.auth.jwt import get_token_expiration_metadata
from fast_domain.auth.manager import get_user_manager
from fast_domain.auth.schemas import ErrorResponse, LogoutResponse, TokenResponse


def create_login_router() -> APIRouter:
    """Create login and logout routes."""
    router = APIRouter()

    @router.post(
        "/login",
        response_model=TokenResponse,
        status_code=status.HTTP_200_OK,
        responses={400: {"model": ErrorResponse, "description": "Invalid credentials"}},
        summary="Login",
        description="Returns a bearer token and optionally sets an auth cookie.",
    )
    async def login(
        response: Response,
        form_data: OAuth2PasswordRequestForm = Depends(),
        user_manager=Depends(get_user_manager),
    ) -> TokenResponse:
        user = await user_manager.authenticate(form_data)
        if user is None or not user.is_active:
            raise HTTPException(status_code=400, detail="LOGIN_BAD_CREDENTIALS")

        strategy = get_jwt_strategy()
        token = await strategy.write_token(user)
        expiration_metadata = get_token_expiration_metadata(token)
        apply_login_cookie(response, token)

        return TokenResponse(
            access_token=token,
            token_type="bearer",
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
        clear_auth_cookie(response)

        return LogoutResponse(success=True, message="Successfully logged out")

    return router


__all__ = ["create_login_router"]
