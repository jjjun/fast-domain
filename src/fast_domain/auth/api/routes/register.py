"""Public registration route."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi_users.exceptions import InvalidPasswordException, UserAlreadyExists
from repom import NulByteError

from fast_domain.auth.backend import AuthMount
from fast_domain.auth.config import AuthProductionConfigError
from fast_domain.auth.schemas import (
    ErrorResponse,
    ManagedUserRead,
    PublicUserCreate,
    UserCreate,
)

from ._shared import raise_invalid_password, to_managed_user_read


def create_register_router(mount: AuthMount) -> APIRouter:
    """Create the public registration route for one auth mount."""
    router = APIRouter()

    @router.post(
        "/register",
        response_model=ManagedUserRead,
        status_code=status.HTTP_201_CREATED,
        responses={400: {"model": ErrorResponse, "description": "User registration failed"}},
        summary="Register",
        description="Registers a general user with the default role.",
    )
    async def register(
        payload: PublicUserCreate,
        user_manager=Depends(mount.get_user_manager),
    ) -> ManagedUserRead:
        create_payload = UserCreate(
            email=payload.email,
            password=payload.password,
            display_name=payload.display_name,
            avatar_url=payload.avatar_url,
            bio=payload.bio,
            role=mount.default_user_role,
            tenant=mount.tenant,
        )
        try:
            user = await user_manager.create(create_payload, safe=True)
        except NulByteError:
            raise
        except UserAlreadyExists as exc:
            raise HTTPException(status_code=400, detail="REGISTER_USER_ALREADY_EXISTS") from exc
        except InvalidPasswordException as exc:
            raise_invalid_password(exc)
        except AuthProductionConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        return to_managed_user_read(user)

    return router


__all__ = ["create_register_router"]
