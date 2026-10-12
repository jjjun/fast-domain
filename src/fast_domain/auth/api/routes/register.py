"""Public registration route."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi_users.exceptions import InvalidPasswordException, UserAlreadyExists
from sqlalchemy.exc import IntegrityError

from fast_domain.auth._config import load_auth_runtime
from fast_domain.auth.backend import AuthMount
from fast_domain.auth.config import AuthProductionConfigError
from fast_domain.auth.manager import requires_admin_password_guard
from fast_domain.auth.rate_limit import get_client_ip, rate_limit_dependency
from fast_domain.auth.schemas import (
    ErrorResponse,
    ManagedUserRead,
    PublicUserCreate,
    RateLimitErrorResponse,
    UserCreate,
)

from ._shared import is_unique_violation, raise_invalid_password, to_managed_user_read


def create_register_router(mount: AuthMount) -> APIRouter:
    """Create the public registration route for one auth mount."""
    auth_config = load_auth_runtime().auth
    # Defense in depth for a consumer that imports create_register_router directly and
    # builds a mount router without going through create_auth_router()/configure_auth().
    if requires_admin_password_guard(mount.default_user_role, auth_config.default_admin_role):
        raise AuthProductionConfigError(
            f"tenant={mount.tenant!r} default_user_role must not be "
            "admin-equivalent when allow_user_registration=True"
        )

    router = APIRouter()
    dependencies = []
    if auth_config.registration_rate_limit_enabled:
        dependencies.append(
            Depends(
                rate_limit_dependency(
                    "registration",
                    limit=auth_config.registration_rate_limit_limit,
                    window_seconds=auth_config.registration_rate_limit_window_seconds,
                    key_fn=lambda request: get_client_ip(request, auth_config) or "unknown",
                )
            )
        )

    @router.post(
        "/register",
        response_model=ManagedUserRead,
        status_code=status.HTTP_201_CREATED,
        responses={
            400: {"model": ErrorResponse, "description": "User registration failed"},
            429: {"model": RateLimitErrorResponse, "description": "Registration rate limit exceeded"},
        },
        dependencies=dependencies,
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
        except UserAlreadyExists as exc:
            raise HTTPException(status_code=400, detail="REGISTER_USER_ALREADY_EXISTS") from exc
        except IntegrityError as exc:
            # Concurrent registrations for the same email can both pass the
            # pre-insert existence check and race to the DB uniqueness
            # constraint; treat that the same as UserAlreadyExists. Anything
            # else (e.g. a NOT NULL or foreign-key violation) is a genuine
            # server-side fault, not a duplicate user, so let it propagate.
            if not is_unique_violation(exc):
                raise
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
