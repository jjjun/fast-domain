"""Authentication routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi_users.exceptions import InvalidPasswordException, UserAlreadyExists
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.auth.backend import (
    configure_auth,
    current_active_user,
    get_jwt_strategy,
)
from fast_domain.auth.jwt import is_asymmetric_jwt_algorithm, public_key_to_jwk
from fast_domain.auth.manager import (
    get_user_manager,
    normalize_avatar_url,
    normalize_bio,
    normalize_display_name,
    normalize_role,
)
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
)
from repom.logging import get_logger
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
        jwks_enabled = config.auth.jwks_enabled
        jwks_path = config.auth.jwks_path
        jwks_cache_control = config.auth.jwks_cache_control
        jwt_algorithm = config.auth.algorithm
        public_key = config.auth.public_key
        key_id = config.auth.key_id
    except ImportError:
        base_path = "/auth"
        allow_registration = True
        jwks_enabled = False
        jwks_path = "/.well-known/jwks.json"
        jwks_cache_control = "public, max-age=300"
        jwt_algorithm = "HS256"
        public_key = None
        key_id = None

    root_router = APIRouter()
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
                bio=payload.bio,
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
            bio=payload.bio,
            role=normalize_role(payload.role),
        )
        try:
            user = await user_manager.create(create_payload, safe=False)
        except UserAlreadyExists as exc:
            raise HTTPException(status_code=400, detail="USER_ALREADY_EXISTS") from exc
        except InvalidPasswordException as exc:
            _raise_invalid_password(exc)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        user.role = normalize_role(payload.role)
        user.is_active = payload.is_active
        # is_superuser は DB / FastAPI Users 互換のためカラムとして残しているが
        # fast-domain の認可ロジックでは role を正とする（Issue #057）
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
        description="Returns users ordered by id. Admin only. Use limit/offset for pagination.",
    )
    async def admin_list_users(
        _: User = Depends(require_admin),
        session: AsyncSession = Depends(get_async_db_session),
        limit: int = Query(default=100, ge=1, le=1000, description="Maximum number of users to return."),
        offset: int = Query(default=0, ge=0, description="Number of users to skip."),
    ) -> list[ManagedUserRead]:
        result = await session.execute(
            select(User).order_by(User.id.asc()).limit(limit).offset(offset)
        )
        users = result.scalars().all()
        return [_to_managed_user_read(user) for user in users]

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
            user.role = normalize_role(updates["role"])
        if "is_active" in updates:
            user.is_active = updates["is_active"]
        if "avatar_url" in updates:
            user.avatar_url = normalize_avatar_url(updates["avatar_url"])
        if "bio" in updates:
            user.bio = normalize_bio(updates["bio"])

        # is_superuser は DB / FastAPI Users 互換のためカラムとして残しているが
        # fast-domain の認可ロジックでは role を正とする（Issue #057）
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
        return MeResponse.model_validate(user)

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
            user.avatar_url = normalize_avatar_url(updates["avatar_url"])
        if "bio" in updates:
            user.bio = normalize_bio(updates["bio"])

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

    root_router.include_router(auth_router)

    if jwks_enabled and public_key and is_asymmetric_jwt_algorithm(jwt_algorithm):
        @root_router.get(
            jwks_path,
            status_code=status.HTTP_200_OK,
            tags=["Authentication"],
            summary="JSON Web Key Set",
            description="Returns public signing keys for access token verification.",
        )
        async def jwks(response: Response) -> dict:
            response.headers["Cache-Control"] = jwks_cache_control
            return {
                "keys": [
                    public_key_to_jwk(
                        public_key,
                        algorithm=jwt_algorithm,
                        key_id=key_id,
                    )
                ]
            }

    return root_router


router = create_auth_router()
