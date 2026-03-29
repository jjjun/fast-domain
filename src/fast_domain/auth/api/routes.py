"""Authentication routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.auth.backend import (
    configure_auth,
    current_active_user,
    get_fastapi_users,
    get_jwt_strategy,
)
from fast_domain.auth.manager import get_user_manager, normalize_display_name
from fast_domain.auth.models import User
from fast_domain.auth.schemas import (
    ErrorResponse,
    LogoutResponse,
    MeResponse,
    ProfileResponse,
    ProfileUpdateRequest,
    TokenResponse,
    UserCreate,
    UserRead,
    UserUpdate,
)
from repom.database import get_async_db_session

router = APIRouter()


def create_auth_router() -> APIRouter:
    """Create the authentication router."""
    configure_auth()
    fastapi_users = get_fastapi_users()

    try:
        from fast_domain.config import config

        base_path = config.auth.base_path
        allow_registration = config.auth.allow_user_registration
    except ImportError:
        base_path = "/auth"
        allow_registration = True

    auth_router = APIRouter(prefix=base_path, tags=["Authentication"])

    @auth_router.post(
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

        try:
            from fast_domain.config import config

            if config.auth.enable_cookie:
                response.set_cookie(
                    key=config.auth.cookie_name,
                    value=token,
                    max_age=config.auth.access_token_expire_minutes * 60,
                    httponly=config.auth.cookie_httponly,
                    secure=config.auth.cookie_secure,
                    samesite=config.auth.cookie_samesite,
                )
        except (ImportError, AttributeError):
            pass

        return TokenResponse(access_token=token, token_type="bearer")

    @auth_router.post(
        "/logout",
        response_model=LogoutResponse,
        status_code=status.HTTP_200_OK,
        summary="Logout",
        description="Clears the auth cookie when cookie auth is enabled.",
    )
    async def logout(response: Response) -> LogoutResponse:
        try:
            from fast_domain.config import config

            if config.auth.enable_cookie:
                response.delete_cookie(
                    key=config.auth.cookie_name,
                    httponly=config.auth.cookie_httponly,
                    secure=config.auth.cookie_secure,
                    samesite=config.auth.cookie_samesite,
                )
        except (ImportError, AttributeError):
            pass

        return LogoutResponse(success=True, message="Successfully logged out")

    if allow_registration:
        auth_router.include_router(fastapi_users.get_register_router(UserRead, UserCreate))

    auth_router.include_router(
        fastapi_users.get_users_router(UserRead, UserUpdate),
        prefix="/users",
    )

    @auth_router.get(
        "/me",
        response_model=MeResponse,
        status_code=status.HTTP_200_OK,
        responses={401: {"model": ErrorResponse, "description": "Not authenticated"}},
        summary="Current user",
        description="Returns the current authenticated user.",
    )
    async def me(user: User = Depends(current_active_user)) -> MeResponse:
        return MeResponse(
            id=user.id,
            email=user.email,
            role=user.role,
            display_name=user.display_name,
            avatar_url=user.avatar_url,
            is_active=user.is_active,
            is_superuser=user.is_superuser,
            is_verified=user.is_verified,
        )

    @auth_router.patch(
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
        user: User = Depends(current_active_user),
        session: AsyncSession = Depends(get_async_db_session),
    ) -> ProfileResponse:
        updates = payload.model_dump(exclude_unset=True)
        if not updates:
            raise HTTPException(status_code=400, detail="No profile fields provided")

        if "display_name" in updates:
            user.display_name = normalize_display_name(updates["display_name"])

        if "avatar_url" in updates:
            avatar_url = updates["avatar_url"]
            user.avatar_url = avatar_url.strip() if isinstance(avatar_url, str) and avatar_url.strip() else None

        session.add(user)
        await session.commit()
        await session.refresh(user)

        return ProfileResponse(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            avatar_url=user.avatar_url,
        )

    return auth_router


router = create_auth_router()
