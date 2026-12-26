"""Admin user management routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi_users.exceptions import InvalidPasswordException, UserAlreadyExists
from repom.database import get_async_db_session
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.auth._config import load_auth_runtime
from fast_domain.auth.capabilities import normalize_capability_name, set_capability
from fast_domain.auth.config import AuthProductionConfigError
from fast_domain.auth.deletion import UserDeletionVetoed, delete_user
from fast_domain.auth.dependencies import require_admin
from fast_domain.auth.manager import get_user_manager_for
from fast_domain.auth.models import User, UserCapability
from fast_domain.auth.normalization import (
    is_admin_equivalent_role,
    normalize_avatar_url,
    normalize_bio,
    normalize_display_name,
    normalize_role,
    normalize_tenant,
)
from fast_domain.auth.schemas import (
    AdminUserCreate,
    AdminUserUpdate,
    CapabilityRead,
    CapabilityValueUpdate,
    ErrorResponse,
    ManagedUserRead,
    UserCreate,
)
from fast_domain.exceptions import is_unique_violation

from ._shared import raise_invalid_password, to_managed_user_read


async def _load_capability_target(
    session: AsyncSession, user_id: int, tenant: str | None
) -> User:
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="USER_NOT_FOUND")
    if tenant is not None:
        try:
            normalized_tenant = normalize_tenant(tenant)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="INVALID_TENANT") from exc
        if normalize_tenant(user.tenant) != normalized_tenant:
            raise HTTPException(status_code=409, detail="CAPABILITY_TENANT_MISMATCH")
    return user


def create_admin_router() -> APIRouter:
    """Create admin user management routes."""
    router = APIRouter()

    @router.post(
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
        session: AsyncSession = Depends(get_async_db_session),
    ) -> ManagedUserRead:
        try:
            tenant = normalize_tenant(payload.tenant)
            user_manager = await get_user_manager_for(tenant)(session=session)
            create_payload = UserCreate(
                email=payload.email,
                password=payload.password,
                is_active=payload.is_active,
                is_superuser=False,
                is_verified=False,
                display_name=payload.display_name,
                avatar_url=payload.avatar_url,
                bio=payload.bio,
                role=normalize_role(payload.role),
                tenant=tenant,
            )
            user = await user_manager.create(create_payload, safe=False)
        except UserAlreadyExists as exc:
            raise HTTPException(status_code=400, detail="USER_ALREADY_EXISTS") from exc
        except IntegrityError as exc:
            # Same duplicate-email race as the public register route: treat a
            # DB-level uniqueness violation the same as UserAlreadyExists.
            # Anything else (e.g. a NOT NULL or foreign-key violation) is a
            # genuine server-side fault, not a duplicate user, so let it
            # propagate.
            if not is_unique_violation(exc):
                raise
            raise HTTPException(status_code=400, detail="USER_ALREADY_EXISTS") from exc
        except InvalidPasswordException as exc:
            raise_invalid_password(exc)
        except AuthProductionConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        return to_managed_user_read(user)

    @router.get(
        "/admin/users",
        response_model=list[ManagedUserRead],
        status_code=status.HTTP_200_OK,
        responses={
            400: {"model": ErrorResponse, "description": "Invalid tenant or capability filter"},
            401: {"model": ErrorResponse, "description": "Not authenticated"},
            403: {"model": ErrorResponse, "description": "Admin role required"},
        },
        summary="List users as admin",
        description=(
            "Returns users ordered by id. Admin only. Use limit/offset for pagination. "
            "Optional tenant and capability filters; omitted returns users from every tenant."
        ),
    )
    async def admin_list_users(
        _: User = Depends(require_admin),
        session: AsyncSession = Depends(get_async_db_session),
        limit: int = Query(default=100, ge=1, le=1000, description="Maximum number of users to return."),
        offset: int = Query(default=0, ge=0, description="Number of users to skip."),
        tenant: str | None = Query(
            default=None,
            min_length=1,
            max_length=50,
            description="Filter by tenant. Omitted returns users from every tenant.",
        ),
        capability: str | None = Query(
            default=None,
            min_length=1,
            max_length=64,
            description="Filter to users with this capability set to true.",
        ),
    ) -> list[ManagedUserRead]:
        statement = select(User)
        if tenant is not None:
            try:
                normalized_tenant = normalize_tenant(tenant)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            statement = statement.where(User.tenant == normalized_tenant)
        if capability is not None:
            try:
                capability_name = normalize_capability_name(capability)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail="INVALID_CAPABILITY_NAME") from exc
            capability_users = select(UserCapability.id).where(
                UserCapability.user_id == User.id,
                UserCapability.name == capability_name,
                UserCapability.value.is_(True),
            )
            statement = statement.where(capability_users.exists())
        statement = statement.order_by(User.id.asc()).limit(limit).offset(offset)
        result = await session.execute(statement)
        users = result.scalars().all()
        return [to_managed_user_read(user) for user in users]

    @router.put(
        "/admin/users/{user_id}/capabilities/{name}",
        response_model=CapabilityRead,
        status_code=status.HTTP_200_OK,
        responses={
            400: {"model": ErrorResponse, "description": "Invalid capability name or tenant"},
            401: {"model": ErrorResponse, "description": "Not authenticated"},
            403: {"model": ErrorResponse, "description": "Admin role required"},
            404: {"model": ErrorResponse, "description": "User not found"},
            409: {"model": ErrorResponse, "description": "Target user belongs to another tenant"},
        },
        summary="Set user capability as admin",
        description="Sets or updates a per-user boolean capability. Admin only.",
    )
    async def admin_set_user_capability(
        user_id: int,
        name: str,
        payload: CapabilityValueUpdate,
        _: User = Depends(require_admin),
        session: AsyncSession = Depends(get_async_db_session),
        tenant: str | None = Query(default=None, min_length=1, max_length=50),
    ) -> CapabilityRead:
        try:
            capability_name = normalize_capability_name(name)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="INVALID_CAPABILITY_NAME") from exc

        await _load_capability_target(session, user_id, tenant)

        await set_capability(session, user_id, capability_name, payload.value)
        await session.commit()
        return CapabilityRead(name=capability_name, value=payload.value)

    @router.delete(
        "/admin/users/{user_id}/capabilities/{name}",
        status_code=status.HTTP_204_NO_CONTENT,
        responses={
            400: {
                "model": ErrorResponse,
                "description": "Invalid capability name or tenant",
            },
            401: {"model": ErrorResponse, "description": "Not authenticated"},
            403: {"model": ErrorResponse, "description": "Admin role required"},
            404: {"model": ErrorResponse, "description": "User not found"},
            409: {
                "model": ErrorResponse,
                "description": "Target user belongs to another tenant",
            },
        },
        summary="Delete user capability as admin",
        description=(
            "Deletes a per-user capability. The optional tenant query must match the target user's tenant. "
            "Without tenant, repeated deletes are safe for any user id. Admin only."
        ),
    )
    async def admin_delete_user_capability(
        user_id: int,
        name: str,
        _: User = Depends(require_admin),
        session: AsyncSession = Depends(get_async_db_session),
        tenant: str | None = Query(default=None, min_length=1, max_length=50),
    ) -> Response:
        try:
            capability_name = normalize_capability_name(name)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="INVALID_CAPABILITY_NAME") from exc
        if tenant is not None:
            await _load_capability_target(session, user_id, tenant)
        await session.execute(
            delete(UserCapability).where(
                UserCapability.user_id == user_id,
                UserCapability.name == capability_name,
            )
        )
        await session.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    @router.patch(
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

        try:
            if "display_name" in updates:
                user.display_name = normalize_display_name(updates["display_name"])
            if "role" in updates:
                new_role = normalize_role(updates["role"])
                auth_config = load_auth_runtime().auth
                if is_admin_equivalent_role(
                    new_role, auth_config.default_admin_role
                ) and normalize_tenant(user.tenant) != normalize_tenant(auth_config.tenant):
                    raise HTTPException(
                        status_code=400, detail="ADMIN_ROLE_REQUIRES_DEFAULT_TENANT"
                    )
                user.role = new_role
            if "is_active" in updates:
                user.is_active = updates["is_active"]
            if "avatar_url" in updates:
                user.avatar_url = normalize_avatar_url(updates["avatar_url"])
            if "bio" in updates:
                user.bio = normalize_bio(updates["bio"])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        session.add(user)
        await session.commit()
        await session.refresh(user)
        return to_managed_user_read(user)

    @router.delete(
        "/admin/users/{user_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        responses={
            400: {"model": ErrorResponse, "description": "Invalid delete request"},
            401: {"model": ErrorResponse, "description": "Not authenticated"},
            403: {"model": ErrorResponse, "description": "Admin role required"},
            404: {"model": ErrorResponse, "description": "User not found"},
            409: {"model": ErrorResponse, "description": "Deletion is blocked or vetoed"},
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

        try:
            await delete_user(session, user, actor_id=current_user.id)
        except UserDeletionVetoed as exc:
            raise HTTPException(status_code=409, detail="USER_DELETION_VETOED") from exc
        except IntegrityError as exc:
            raise HTTPException(
                status_code=409,
                detail="USER_DELETE_BLOCKED_BY_REFERENCES",
            ) from exc
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return router


__all__ = ["create_admin_router"]
