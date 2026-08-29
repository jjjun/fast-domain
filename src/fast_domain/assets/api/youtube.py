from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile
from repom.database import get_async_db_session
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.assets.api.common import (
    create_asset_response,
    delete_image_subresource,
    item_response,
    upload_image_subresource,
)
from fast_domain.assets.models.asset_item import AssetType
from fast_domain.assets.models.asset_item_youtube import ThumbnailSyncStatus
from fast_domain.assets.schemas.asset_item import (
    AssetItemYoutubeCreate,
    AssetItemYoutubeCreateResponse,
    AssetItemYoutubeDownloadDeleteResponse,
    AssetItemYoutubeDownloadRequest,
    AssetItemYoutubeDownloadRequestResponse,
    AssetItemYoutubeDownloadUpdate,
    AssetItemYoutubeDownloadUpdateResponse,
)
from fast_domain.assets.serializers import serialize_asset_item
from fast_domain.assets.services.youtube_download_orchestrator import (
    delete_download,
    request_download,
    update_download_settings,
)
from fast_domain.auth.dependencies import get_current_user_with_role
from fast_domain.config import config as fast_domain_config
from fast_domain.exceptions import (
    ConflictError,
    ResourceNotFoundError,
    ServiceUnavailableError,
)

router = APIRouter(
    prefix="/assets",
    tags=["assets"],
    dependencies=[Depends(get_current_user_with_role("admin"))],
)


def _raise_http_for_youtube_download_exception(exc: Exception) -> None:
    """Map orchestrator exceptions to this router's HTTP status contract.

    Not `raise_http_from_service_exception`: that helper maps `ConflictError`
    to 500 and has no 503 path, which would change the status code for the
    download flows' 409/503 cases.
    """
    if isinstance(exc, ResourceNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, ServiceUnavailableError):
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if isinstance(exc, ConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    raise exc


@router.post("/youtubes", response_model=AssetItemYoutubeCreateResponse)
async def create_asset_item_youtube(
    request: AssetItemYoutubeCreate,
    session: AsyncSession = Depends(get_async_db_session),
):
    """Register a YouTube asset with optional metadata enrichment."""
    return await create_asset_response(
        asset_type="youtube",
        session=session,
        title=request.title,
        note=request.note,
        metadata=request.meta,
        youtube_url=request.youtube_url,
        visibility=request.visibility,
        download_requested=request.download_requested,
        download_mode=request.download_mode,
        source="admin",
    )


@router.patch(
    "/youtubes/{item_id}/download",
    response_model=AssetItemYoutubeDownloadUpdateResponse,
)
async def update_youtube_download_settings(
    item_id: int,
    payload: AssetItemYoutubeDownloadUpdate,
    session: AsyncSession = Depends(get_async_db_session),
):
    """Update download settings for a YouTube asset."""
    try:
        result = await update_download_settings(session, item_id, payload)
    except Exception as exc:
        _raise_http_for_youtube_download_exception(exc)
    return item_response(serialize_asset_item(result.asset))


@router.post(
    "/youtubes/{item_id}/download-request",
    response_model=AssetItemYoutubeDownloadRequestResponse,
)
async def request_youtube_download(
    item_id: int,
    payload: AssetItemYoutubeDownloadRequest = Body(
        default_factory=AssetItemYoutubeDownloadRequest
    ),
    session: AsyncSession = Depends(get_async_db_session),
):
    """Mark a YouTube asset as queued and enqueue its download task."""
    try:
        result = await request_download(session, item_id, payload)
    except Exception as exc:
        _raise_http_for_youtube_download_exception(exc)
    return {
        "item": serialize_asset_item(result.asset),
        "task_log_id": result.task_log_id,
        "arq_job_id": result.arq_job_id,
        "status": result.status,
    }


@router.delete(
    "/youtubes/{item_id}/download",
    response_model=AssetItemYoutubeDownloadDeleteResponse,
)
async def delete_youtube_download(
    item_id: int, session: AsyncSession = Depends(get_async_db_session)
):
    """Delete downloaded media files owned by a YouTube asset."""
    try:
        result = await delete_download(session, item_id)
    except Exception as exc:
        _raise_http_for_youtube_download_exception(exc)
    return {
        "item": serialize_asset_item(result.asset),
        "file_deleted": result.file_deleted,
        "status": "deleted",
    }


@router.put("/youtubes/{item_id}/thumbnail")
async def upload_youtube_thumbnail(
    item_id: int,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_async_db_session),
):
    """Upload or replace a YouTube asset's thumbnail image."""
    return await upload_image_subresource(
        item_id=item_id,
        file=file,
        session=session,
        expected_type=AssetType.YOUTUBE,
        detail_attr="youtube",
        not_found_detail="YouTube asset not found",
        storage_path_attr="thumbnail_storage_path",
        status_attr="thumbnail_sync_status",
        synced_at_attr="thumbnail_synced_at",
        manual_status_value=ThumbnailSyncStatus.MANUAL,
        allowed_formats=fast_domain_config.assets.thumbnail_allowed_formats,
        max_size=fast_domain_config.assets.thumbnail_max_size_bytes,
        group="youtube",
        filename_factory=lambda youtube, ext: f"yt_thumb_{youtube.video_id}{ext}",
        default_ext=".jpg",
    )


@router.delete("/youtubes/{item_id}/thumbnail")
async def delete_youtube_thumbnail(
    item_id: int, session: AsyncSession = Depends(get_async_db_session)
):
    """Delete a YouTube asset's thumbnail file."""
    return await delete_image_subresource(
        item_id=item_id,
        session=session,
        expected_type=AssetType.YOUTUBE,
        detail_attr="youtube",
        not_found_detail="YouTube asset not found",
        storage_path_attr="thumbnail_storage_path",
        status_attr="thumbnail_sync_status",
        synced_at_attr="thumbnail_synced_at",
        none_status_value=ThumbnailSyncStatus.NONE,
    )
