from fastapi import APIRouter, Depends, File, UploadFile
from repom.database import get_async_db_session
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.assets.api.common import (
    create_asset_response,
    delete_image_subresource,
    upload_image_subresource,
)
from fast_domain.assets.schemas.asset_item import (
    AssetItemLinkCreate,
    AssetItemLinkCreateResponse,
)
from fast_domain.assets.services.asset_image_subresource_service import (
    LINK_SCREENSHOT,
)
from fast_domain.auth.dependencies import get_current_user_with_role

router = APIRouter(
    prefix="/assets",
    tags=["assets"],
    dependencies=[Depends(get_current_user_with_role("admin"))],
)


@router.post("/links", response_model=AssetItemLinkCreateResponse)
async def create_asset_item_link(
    request: AssetItemLinkCreate, session: AsyncSession = Depends(get_async_db_session)
):
    """Register a link asset with optional metadata enrichment."""
    return await create_asset_response(
        asset_type="link",
        session=session,
        title=request.title,
        note=request.note,
        metadata=request.meta,
        url=request.url,
        link_type=request.link_type,
        site_name=request.site_name,
        description=request.description,
        visibility=request.visibility,
        source="admin",
    )


@router.put("/links/{item_id}/screenshot")
async def upload_link_screenshot(
    item_id: int,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_async_db_session),
):
    """Upload or replace a Link asset's screenshot image."""
    return await upload_image_subresource(
        item_id=item_id,
        file=file,
        session=session,
        spec=LINK_SCREENSHOT,
    )


@router.delete("/links/{item_id}/screenshot")
async def delete_link_screenshot(
    item_id: int, session: AsyncSession = Depends(get_async_db_session)
):
    """Delete a Link asset's screenshot file."""
    return await delete_image_subresource(
        item_id=item_id,
        session=session,
        spec=LINK_SCREENSHOT,
    )
