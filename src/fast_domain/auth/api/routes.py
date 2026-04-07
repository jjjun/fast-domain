"""Authentication routes."""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi_users.exceptions import InvalidPasswordException, UserAlreadyExists
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.auth.backend import (
    configure_auth,
    current_active_user,
    get_jwt_strategy,
)
from fast_domain.auth.manager import get_user_manager, normalize_display_name
from fast_domain.auth.dependencies import require_admin
from fast_domain.auth.models import User
from fast_domain.auth.schemas import (
    AdminUserCreate,
    AdminUserUpdate,
    ErrorResponse,
    LogoutResponse,
    ManagedUserRead,
    MeResponse,
    ProfileResponse,
    ProfileUpdateRequest,
    PublicUserCreate,
    TokenResponse,
    UserCreate,
    UserRead,
)
from fast_domain.logging import get_logger
from repom.database import get_async_db_session

router = APIRouter()
logger = get_logger(__name__)


def create_auth_router() -> APIRouter:
    """Create the authentication router."""
    configure_auth()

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

    def _to_managed_user_read(user: User) -> ManagedUserRead:
        return ManagedUserRead.model_validate(user)

    def _normalize_role(role: str) -> str:
        normalized = role.strip()
        if not normalized:
            raise HTTPException(status_code=400, detail="role must not be blank")
        return normalized[:50]

    def _raise_invalid_password(exc: InvalidPasswordException) -> None:
        reason = exc.reason or "Invalid password"
        raise HTTPException(status_code=400, detail=reason) from exc

    if allow_registration:
        @auth_router.post(
            "/register",
            response_model=ManagedUserRead,
            status_code=status.HTTP_201_CREATED,
            responses={400: {"model": ErrorResponse, "description": "User registration failed"}},
            summary="Register",
            description="Registers a general user with the default role.",
        )
        async def register(
            payload: PublicUserCreate,
            user_manager=Depends(get_user_manager),
        ) -> ManagedUserRead:
            create_payload = UserCreate(
                email=payload.email,
                password=payload.password,
                display_name=payload.display_name,
                avatar_url=payload.avatar_url,
                role=None,
            )
            try:
                user = await user_manager.create(create_payload, safe=True)
            except UserAlreadyExists as exc:
                raise HTTPException(status_code=400, detail="REGISTER_USER_ALREADY_EXISTS") from exc
            except InvalidPasswordException as exc:
                _raise_invalid_password(exc)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

            return _to_managed_user_read(user)

    @auth_router.post(
        "/admin/users",
        response_model=ManagedUserRead,
        status_code=status.HTTP_201_CREATED,
        responses={
            400: {"model": ErrorResponse, "description": "Invalid admin create payload"},
            401: {"model": ErrorResponse, "description": "Not authenticated"},
            403: {"model": ErrorResponse, "description": "Admin role required"},
        },
        summary="Create user as admin",
        description="Creates a user with an explicit role. Admin only.",
    )
    async def admin_create_user(
        payload: AdminUserCreate,
        _: User = Depends(require_admin),
        user_manager=Depends(get_user_manager),
        session: AsyncSession = Depends(get_async_db_session),
    ) -> ManagedUserRead:
        create_payload = UserCreate(
            email=payload.email,
            password=payload.password,
            display_name=payload.display_name,
            avatar_url=payload.avatar_url,
            role=_normalize_role(payload.role),
        )
        try:
            user = await user_manager.create(create_payload, safe=False)
        except UserAlreadyExists as exc:
            raise HTTPException(status_code=400, detail="USER_ALREADY_EXISTS") from exc
        except InvalidPasswordException as exc:
            _raise_invalid_password(exc)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        user.role = _normalize_role(payload.role)
        user.is_active = payload.is_active
        user.is_superuser = False
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return _to_managed_user_read(user)

    @auth_router.get(
        "/admin/users",
        response_model=list[ManagedUserRead],
        status_code=status.HTTP_200_OK,
        responses={
            401: {"model": ErrorResponse, "description": "Not authenticated"},
            403: {"model": ErrorResponse, "description": "Admin role required"},
        },
        summary="List users as admin",
        description="Returns all users ordered by id. Admin only.",
    )
    async def admin_list_users(
        _: User = Depends(require_admin),
        session: AsyncSession = Depends(get_async_db_session),
    ) -> list[ManagedUserRead]:
        total_start = time.perf_counter()

        db_query_start = time.perf_counter()
        result = await session.execute(select(User).order_by(User.id.asc()))
        users = result.scalars().all()
        db_query_elapsed_ms = (time.perf_counter() - db_query_start) * 1000

        serialize_start = time.perf_counter()
        serialized = [_to_managed_user_read(user) for user in users]
        serialize_elapsed_ms = (time.perf_counter() - serialize_start) * 1000
        total_elapsed_ms = (time.perf_counter() - total_start) * 1000

        logger.info(
            "endpoint=/auth/admin/users phase=db_query elapsed_ms=%.2f rows=%s",
            db_query_elapsed_ms,
            len(users),
        )
        logger.info(
            "endpoint=/auth/admin/users phase=serialize elapsed_ms=%.2f rows=%s",
            serialize_elapsed_ms,
            len(users),
        )
        logger.info(
            "endpoint=/auth/admin/users phase=total elapsed_ms=%.2f rows=%s",
            total_elapsed_ms,
            len(users),
        )
        return serialized

    @auth_router.patch(
        "/admin/users/{user_id}",
        response_model=ManagedUserRead,
        status_code=status.HTTP_200_OK,
        responses={
            400: {"model": ErrorResponse, "description": "Invalid admin update payload"},
            401: {"model": ErrorResponse, "description": "Not authenticated"},
            403: {"model": ErrorResponse, "description": "Admin role required"},
            404: {"model": ErrorResponse, "description": "User not found"},
        },
        summary="Update user as admin",
        description="Updates role-managed fields for any user. Admin only.",
    )
    async def admin_update_user(
        user_id: int,
        payload: AdminUserUpdate,
        _: User = Depends(require_admin),
        session: AsyncSession = Depends(get_async_db_session),
    ) -> ManagedUserRead:
        result = await session.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if user is None:
            raise HTTPException(status_code=404, detail="USER_NOT_FOUND")

        updates = payload.model_dump(exclude_unset=True)
        if not updates:
            raise HTTPException(status_code=400, detail="No admin fields provided")

        if "display_name" in updates:
            user.display_name = normalize_display_name(updates["display_name"])
        if "role" in updates:
            user.role = _normalize_role(updates["role"])
        if "is_active" in updates:
            user.is_active = updates["is_active"]
        if "avatar_url" in updates:
            avatar_url = updates["avatar_url"]
            user.avatar_url = avatar_url.strip() if isinstance(avatar_url, str) and avatar_url.strip() else None

        user.is_superuser = False
        session.add(user)
        await session.commit()
        await session.refresh(user)
        return _to_managed_user_read(user)

    @auth_router.delete(
        "/admin/users/{user_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        responses={
            400: {"model": ErrorResponse, "description": "Invalid delete request"},
            401: {"model": ErrorResponse, "description": "Not authenticated"},
            403: {"model": ErrorResponse, "description": "Admin role required"},
            404: {"model": ErrorResponse, "description": "User not found"},
        },
        summary="Delete user as admin",
        description="Deletes a user account. Admin only.",
    )
    async def admin_delete_user(
        user_id: int,
        current_user: User = Depends(require_admin),
        session: AsyncSession = Depends(get_async_db_session),
    ) -> Response:
        if current_user.id == user_id:
            raise HTTPException(status_code=400, detail="ADMIN_SELF_DELETE_NOT_ALLOWED")

        result = await session.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if user is None:
            raise HTTPException(status_code=404, detail="USER_NOT_FOUND")

        await session.delete(user)
        await session.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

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
