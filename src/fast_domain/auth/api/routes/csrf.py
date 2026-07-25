"""CSRF token delivery route."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from fast_domain.auth._config import load_auth_config_or_default
from fast_domain.auth.backend import current_active_user
from fast_domain.auth.csrf import CSRF_HEADER_NAME, issue_csrf_token
from fast_domain.auth.models import User


class CSRFTokenResponse(BaseModel):
    """CSRF token returned for cookie-authenticated browser clients."""

    csrf_token: str = Field(..., description="CSRF token.")


def create_csrf_router() -> APIRouter:
    """Create the CSRF token delivery router."""
    router = APIRouter()

    @router.get("/csrf", response_model=CSRFTokenResponse, status_code=status.HTTP_200_OK)
    async def get_csrf_token(
        request: Request,
        response: Response,
        _: User = Depends(current_active_user),
    ) -> CSRFTokenResponse:
        auth_config = load_auth_config_or_default().auth
        cookie_token = request.cookies.get(auth_config.cookie_name)
        if cookie_token is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="CSRF tokens require cookie authentication",
            )
        csrf_token = issue_csrf_token(cookie_token)
        response.headers[CSRF_HEADER_NAME] = csrf_token
        response.set_cookie(
            key=auth_config.csrf_cookie_name,
            value=csrf_token,
            max_age=auth_config.csrf_token_ttl_seconds,
            httponly=False,
            secure=auth_config.cookie_secure,
            samesite=auth_config.cookie_samesite,
        )
        return CSRFTokenResponse(csrf_token=csrf_token)

    return router


__all__ = ["create_csrf_router"]
