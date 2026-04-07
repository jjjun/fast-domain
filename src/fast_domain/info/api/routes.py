from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from repom.database import get_async_db_session
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.auth.dependencies import get_current_user_with_role
from fast_domain.info.schemas import RuntimeInfoResponse
from fast_domain.info.service import collect_runtime_info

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
):
    info = await collect_runtime_info(session, include_assets_fs=include_assets_fs)
    return info.to_dict()
