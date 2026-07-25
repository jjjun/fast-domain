from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Query
from repom.database import get_async_db_session
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.auth.dependencies import get_current_user_with_role
from fast_domain.info.schemas import FileDescriptorInfoResponse, RuntimeInfoResponse
from fast_domain.info.service import collect_file_descriptor_info, collect_runtime_info

router = APIRouter(
    tags=["Info"],
    dependencies=[Depends(get_current_user_with_role("admin"))],
)


@router.get("/info", response_model=RuntimeInfoResponse)
async def get_runtime_info(
    session: AsyncSession = Depends(get_async_db_session),
    include_assets_fs: bool = Query(
        True,
        description="When false, skip filesystem scan for asset upload directories.",
    ),
    include_database_size: bool = Query(
        False,
        description="When true, include PostgreSQL database size query in the response.",
    ),
):
    info = await collect_runtime_info(
        session,
        include_assets_fs=include_assets_fs,
        include_database_size=include_database_size,
    )
    return info.to_dict()


@router.get("/info/fds", response_model=FileDescriptorInfoResponse)
async def get_file_descriptor_info():
    info = await asyncio.to_thread(collect_file_descriptor_info)
    return info.to_dict()
