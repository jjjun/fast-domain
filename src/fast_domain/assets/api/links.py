from uuid import uuid4

from fastapi import APIRouter, Depends, File, UploadFile
from repom.database import get_async_db_session
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.assets.api.common import (
    create_asset_response,
    delete_image_subresource,
    upload_image_subresource,
)
from fast_domain.assets.models.asset_item import AssetType
from fast_domain.assets.models.asset_item_link import ScreenshotSyncStatus
from fast_domain.assets.schemas.asset_item import (
    AssetItemLinkCreate,
    AssetItemLinkCreateResponse,
)
from fast_domain.auth.dependencies import get_current_user_with_role
from fast_domain.config import config as fast_domain_config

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
        expected_type=AssetType.LINK,
        detail_attr="link",
        not_found_detail="Link asset not found",
        storage_path_attr="screenshot_storage_path",
        status_attr="screenshot_sync_status",
        synced_at_attr="screenshot_synced_at",
        manual_status_value=ScreenshotSyncStatus.MANUAL,
        allowed_formats=fast_domain_config.assets.screenshot_allowed_formats,
        max_size=fast_domain_config.assets.screenshot_max_size_bytes,
        group="link",
        filename_factory=lambda _link, ext: (
            f"link_screenshot_{item_id}_{uuid4().hex}{ext}"
        ),
    )


@router.delete("/links/{item_id}/screenshot")
async def delete_link_screenshot(
    item_id: int, session: AsyncSession = Depends(get_async_db_session)
):
    """Delete a Link asset's screenshot file."""
    return await delete_image_subresource(
        item_id=item_id,
        session=session,
        expected_type=AssetType.LINK,
        detail_attr="link",
        not_found_detail="Link asset not found",
        storage_path_attr="screenshot_storage_path",
        status_attr="screenshot_sync_status",
        synced_at_attr="screenshot_synced_at",
        none_status_value=ScreenshotSyncStatus.NONE,
    )
