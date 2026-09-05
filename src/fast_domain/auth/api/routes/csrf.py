"""CSRF token delivery route."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from fast_domain.auth.backend import AuthMount, apply_csrf_cookie
from fast_domain.auth.csrf import CSRF_HEADER_NAME, issue_csrf_token
from fast_domain.auth.models import User


class CSRFTokenResponse(BaseModel):
    """CSRF token returned for cookie-authenticated browser clients."""

    csrf_token: str = Field(..., description="CSRF token.")


def create_csrf_router(mount: AuthMount) -> APIRouter:
    """Create the CSRF token delivery router for one auth mount."""
    router = APIRouter()

    @router.get("/csrf", response_model=CSRFTokenResponse, status_code=status.HTTP_200_OK)
    async def get_csrf_token(
        request: Request,
        response: Response,
        _: User = Depends(mount.current_active_user),
    ) -> CSRFTokenResponse:
        cookie_token = request.cookies.get(mount.cookie_name)
        if cookie_token is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="CSRF tokens require cookie authentication",
            )
        csrf_token = issue_csrf_token(cookie_token)
        response.headers[CSRF_HEADER_NAME] = csrf_token
        apply_csrf_cookie(response, csrf_token, mount)
        return CSRFTokenResponse(csrf_token=csrf_token)

    return router


__all__ = ["create_csrf_router"]
