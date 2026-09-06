"""Current user and profile routes."""

from __future__ import annotations

from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, status
from repom.database import get_async_db_session
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.auth.models import User
from fast_domain.auth.normalization import (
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


def create_profile_router(current_user_dependency: Callable) -> APIRouter:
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
