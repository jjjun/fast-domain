from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile
from repom.database import get_async_db_session
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.assets.api.common import (
    create_asset_response,
    delete_image_subresource,
    get_typed_asset_or_404,
    item_response,
    upload_image_subresource,
)
from fast_domain.assets.models.asset_item import AssetType
from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    ThumbnailSyncStatus,
    YoutubeDownloadStatus,
)
from fast_domain.assets.repositories.asset_item import AssetItemRepository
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
from fast_domain.assets.services.asset_item_service import AssetItemService
from fast_domain.assets.services.youtube_download_service import (
    YoutubeDownloadFileDeletionError,
    delete_youtube_download_files,
    reset_youtube_download_state,
    sanitize_download_error,
)
from fast_domain.auth.dependencies import get_current_user_with_role
from fast_domain.config import config as fast_domain_config
from fast_domain.invoke.registry import TaskRegistryNotReadyError
from fast_domain.invoke.service import (
    TaskNotApiEnabledError,
    TaskNotFoundError,
    enqueue_invoke_task_allowing_duplicate_task_log,
)

router = APIRouter(
    prefix="/assets",
    tags=["assets"],
    dependencies=[Depends(get_current_user_with_role("admin"))],
)


async def _get_youtube_asset_or_404(
    *,
    item_id: int,
    session: AsyncSession,
    not_found_detail: str = "YouTube asset not found",
):
    return await get_typed_asset_or_404(
        item_id=item_id,
        session=session,
        expected_type=AssetType.YOUTUBE,
        detail_attr="youtube",
        not_found_detail=not_found_detail,
    )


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
    service = AssetItemService(session=session)
    _, youtube = await _get_youtube_asset_or_404(item_id=item_id, session=session)
    if payload.download_requested is not None:
        if payload.download_requested is False:
            await _cancel_youtube_download_request_if_queued(youtube)
        youtube.download_requested = payload.download_requested
    if payload.download_mode is not None:
        youtube.download_mode = payload.download_mode
    await session.commit()
    asset = await service.get_asset_by_id(
        item_id, options=AssetItemRepository.detail_load_options()
    )
    return item_response(serialize_asset_item(asset))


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
    if not fast_domain_config.assets.youtube_download_enabled:
        raise HTTPException(status_code=409, detail="YouTube download is disabled")
    if not getattr(fast_domain_config.arq, "enable", False):
        raise HTTPException(status_code=503, detail="ARQ is not enabled")
    service = AssetItemService(session=session)
    asset, youtube = await _get_youtube_asset_or_404(item_id=item_id, session=session)
    if youtube.download_status in {
        YoutubeDownloadStatus.QUEUED,
        YoutubeDownloadStatus.PROCESSING,
    }:
        raise HTTPException(
            status_code=409, detail="YouTube download is already queued or processing"
        )
    if youtube.download_status == YoutubeDownloadStatus.MANUAL:
        raise HTTPException(
            status_code=409,
            detail="YouTube download is set to manual; update the download status before requesting",
        )
    now = datetime.now(timezone.utc)
    youtube.download_requested = True
    if payload.download_mode is not None:
        youtube.download_mode = payload.download_mode
    youtube.download_status = YoutubeDownloadStatus.NONE
    youtube.download_requested_at = now
    youtube.download_started_at = None
    youtube.download_finished_at = None
    youtube.download_error = ""
    youtube.download_task_log_id = None
    youtube.download_arq_job_id = None
    await session.commit()
    try:
        enqueue_result = await enqueue_invoke_task_allowing_duplicate_task_log(
            "assets.youtube.download", asset_ids=str(item_id), force=False
        )
    except (
        TaskNotFoundError,
        TaskNotApiEnabledError,
        TaskRegistryNotReadyError,
    ) as exc:
        await _mark_youtube_download_enqueue_failed(session, item_id, exc)
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        await _mark_youtube_download_enqueue_failed(session, item_id, exc)
        raise HTTPException(
            status_code=503, detail=f"Failed to enqueue YouTube download: {exc}"
        ) from exc
    await session.refresh(asset.youtube)
    asset.youtube.download_task_log_id = int(enqueue_result["task_log_id"])
    asset.youtube.download_arq_job_id = enqueue_result.get("arq_job_id") or None
    if asset.youtube.download_status == YoutubeDownloadStatus.NONE:
        asset.youtube.download_status = YoutubeDownloadStatus.QUEUED
    await session.commit()
    asset = await service.get_asset_by_id(
        item_id, options=AssetItemRepository.detail_load_options()
    )
    return {
        "item": serialize_asset_item(asset),
        "task_log_id": enqueue_result["task_log_id"],
        "arq_job_id": enqueue_result.get("arq_job_id") or None,
        "status": enqueue_result["status"],
    }


@router.delete(
    "/youtubes/{item_id}/download",
    response_model=AssetItemYoutubeDownloadDeleteResponse,
)
async def delete_youtube_download(
    item_id: int, session: AsyncSession = Depends(get_async_db_session)
):
    """Delete downloaded media files owned by a YouTube asset."""
    service = AssetItemService(session=session)
    _, youtube = await _get_youtube_asset_or_404(item_id=item_id, session=session)
    if youtube.download_status == YoutubeDownloadStatus.PROCESSING:
        raise HTTPException(
            status_code=409,
            detail="YouTube download is already processing and cannot be deleted",
        )
    if youtube.download_status == YoutubeDownloadStatus.QUEUED:
        raise HTTPException(
            status_code=409,
            detail="Queued YouTube download must be cancelled before deletion",
        )
    if youtube.download_status == YoutubeDownloadStatus.MANUAL:
        raise HTTPException(
            status_code=409,
            detail="Manual YouTube download state cannot be deleted through this endpoint",
        )
    try:
        file_deleted = delete_youtube_download_files(youtube)
    except YoutubeDownloadFileDeletionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    reset_youtube_download_state(youtube)
    await session.commit()
    asset = await service.get_asset_by_id(
        item_id, options=AssetItemRepository.detail_load_options()
    )
    return {
        "item": serialize_asset_item(asset),
        "file_deleted": file_deleted,
        "status": "deleted",
    }


async def _mark_youtube_download_enqueue_failed(
    session: AsyncSession, item_id: int, exc: Exception
) -> None:
    try:
        _, youtube = await _get_youtube_asset_or_404(item_id=item_id, session=session)
    except HTTPException:
        return
    youtube.download_status = YoutubeDownloadStatus.FAILED
    youtube.download_error = sanitize_download_error(
        f"Failed to enqueue YouTube download: {exc}"
    )
    youtube.download_finished_at = datetime.now(timezone.utc)
    await session.commit()


async def _cancel_youtube_download_request_if_queued(
    youtube: AssetItemYoutubeModel,
) -> None:
    if youtube.download_status == YoutubeDownloadStatus.PROCESSING:
        raise HTTPException(
            status_code=409,
            detail="YouTube download is already processing and cannot be cancelled",
        )
    if youtube.download_status != YoutubeDownloadStatus.QUEUED:
        return
    if youtube.download_arq_job_id:
        try:
            aborted = await _abort_arq_job(youtube.download_arq_job_id)
        except Exception as exc:
            raise HTTPException(
                status_code=503,
                detail=f"Failed to cancel queued YouTube download job: {exc}",
            ) from exc
        if not aborted:
            raise HTTPException(
                status_code=409,
                detail="Queued YouTube download job could not be cancelled",
            )
    youtube.download_status = YoutubeDownloadStatus.NONE
    youtube.download_task_log_id = None
    youtube.download_arq_job_id = None
    youtube.download_started_at = None
    youtube.download_finished_at = None
    youtube.download_error = ""


async def _abort_arq_job(arq_job_id: str) -> bool:
    from arq.jobs import Job

    from fast_domain.arq.dependencies import get_redis_pool

    return await Job(arq_job_id, await get_redis_pool()).abort(timeout=1)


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
