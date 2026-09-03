"""Per-asset job outcome log read endpoint."""

from fastapi import APIRouter, Depends, Query
from repom.database import get_async_db_session
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.assets.repositories.asset_item_job_log import (
    AssetItemJobLogFilterParams,
    AssetItemJobLogRepository,
)
from fast_domain.assets.schemas.asset_item import AssetItemJobLogListResponse
from fast_domain.auth.dependencies import get_current_user_with_role
from fast_domain.dependencies import pagination_params
from fast_domain.endpoints import list_endpoint
from fast_domain.repom import build_order_by_query_depends

router = APIRouter(
    prefix="/assets",
    tags=["assets"],
    dependencies=[Depends(get_current_user_with_role("admin"))],
)


@router.get("/job-logs", response_model=AssetItemJobLogListResponse)
@list_endpoint(AssetItemJobLogRepository, include_count=True)
async def list_asset_job_logs(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(AssetItemJobLogRepository)),
    filter_params: AssetItemJobLogFilterParams = Depends(
        AssetItemJobLogFilterParams.as_query_depends()
    ),
    include_count: bool = Query(
        True,
        description="When false, skip total count query for faster list retrieval.",
    ),
    session: AsyncSession = Depends(get_async_db_session),
):
    """List per-asset job outcomes: YouTube downloads, thumbnail syncs, link screenshots, site checks."""
