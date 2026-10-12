"""Current user and profile routes."""

from __future__ import annotations

from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, Response, status
from repom.database import get_async_db_session
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.auth._config import load_auth_runtime
from fast_domain.auth.backend import (
    AuthMount,
    clear_auth_cookie,
    clear_csrf_cookie,
    clear_login_device_cookie,
)
from fast_domain.auth.deletion import UserDeletionVetoed, delete_user
from fast_domain.auth.models import User
from fast_domain.auth.normalization import (
    is_admin_equivalent_role,
    normalize_avatar_url,
    normalize_bio,
    normalize_display_name,
)
from fast_domain.auth.schemas import (
    ErrorResponse,
    MeResponse,
    ProfileResponse,
    ProfileUpdateRequest,
)


def create_profile_router(current_user_dependency: Callable, mount: AuthMount) -> APIRouter:
    """Create current user and profile routes bound to one mount's current user."""
    router = APIRouter()

    @router.get(
        "/me",
        response_model=MeResponse,
        status_code=status.HTTP_200_OK,
        responses={401: {"model": ErrorResponse, "description": "Not authenticated"}},
        summary="Current user",
        description="Returns the current authenticated user.",
    )
    async def me(user: User = Depends(current_user_dependency)) -> MeResponse:
        return MeResponse.model_validate(user)

    if mount.allow_self_deletion:

        @router.delete(
            "/me",
            status_code=status.HTTP_204_NO_CONTENT,
            responses={
                400: {"model": ErrorResponse, "description": "Admin self-deletion is not allowed"},
                401: {"model": ErrorResponse, "description": "Not authenticated"},
                409: {"model": ErrorResponse, "description": "Deletion is blocked or vetoed"},
            },
            summary="Delete current user",
            description="Deletes the current user's account and clears this mount's cookies.",
        )
        async def delete_current_user(
            response: Response,
            user: User = Depends(current_user_dependency),
            session: AsyncSession = Depends(get_async_db_session),
        ) -> Response:
            auth_config = load_auth_runtime().auth
            if is_admin_equivalent_role(user.role, auth_config.default_admin_role):
                raise HTTPException(
                    status_code=400,
                    detail="ADMIN_SELF_DELETE_NOT_ALLOWED",
                )

            try:
                await delete_user(session, user, actor_id=user.id)
            except UserDeletionVetoed as exc:
                raise HTTPException(
                    status_code=409,
                    detail="USER_DELETION_VETOED",
                ) from exc
            except IntegrityError as exc:
                raise HTTPException(
                    status_code=409,
                    detail="USER_DELETE_BLOCKED_BY_REFERENCES",
                ) from exc

            clear_auth_cookie(response, mount)
            clear_csrf_cookie(response, mount)
            clear_login_device_cookie(response, mount)
            response.status_code = status.HTTP_204_NO_CONTENT
            return response

    @router.patch(
        "/profile",
        response_model=ProfileResponse,
        status_code=status.HTTP_200_OK,
        responses={
            400: {"model": ErrorResponse, "description": "Invalid profile payload"},
            401: {"model": ErrorResponse, "description": "Not authenticated"},
        },
        summary="Update profile",
        description="Updates the current user's display name and avatar URL.",
    )
    async def update_profile(
        payload: ProfileUpdateRequest,
        user: User = Depends(current_user_dependency),
        session: AsyncSession = Depends(get_async_db_session),
    ) -> ProfileResponse:
        updates = payload.model_dump(exclude_unset=True)
        if not updates:
            raise HTTPException(status_code=400, detail="No profile fields provided")

        try:
            if "display_name" in updates:
                user.display_name = normalize_display_name(updates["display_name"])

            if "avatar_url" in updates:
                user.avatar_url = normalize_avatar_url(updates["avatar_url"])
            if "bio" in updates:
                user.bio = normalize_bio(updates["bio"])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        session.add(user)
        await session.commit()
        await session.refresh(user)

        return ProfileResponse(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            avatar_url=user.avatar_url,
            bio=user.bio,
        )

    return router


__all__ = ["create_profile_router"]
