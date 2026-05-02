import json
import mimetypes
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from repom.database import get_async_db_session
from repom import build_order_by_query_depends
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.auth.dependencies import get_current_user_with_role, get_optional_user
from fast_domain.auth.models import User
from fast_domain.assets.repositories.asset_item import AssetItemFilterParams, AssetItemRepository
from fast_domain.assets.repositories.asset_item_tag import AssetItemTagFilterParams, AssetItemTagRepository
from fast_domain.assets.models.asset_item import AssetType, AssetVisibility
from fast_domain.assets.models.asset_item_youtube import (
    AssetItemYoutubeModel,
    ThumbnailSyncStatus,
    YoutubeDownloadStatus,
)
from fast_domain.assets.models.asset_item_link import ScreenshotSyncStatus
from fast_domain.assets.schemas.asset_item import (
    AddTagsRequest,
    AddTagsResponse,
    BulkAssetTagMutationResponse,
    BulkRemoveAssetTagsRequest,
    AssetItemAudioCreateResponse,
    AssetItemDeleteResponse,
    AssetItemDetailResponse,
    AssetItemImageCreateResponse,
    AssetItemLinkCreate,
    AssetItemLinkCreateResponse,
    AssetItemListResponse,
    AssetItemRestoreResponse,
    AssetSourceListResponse,
    AssetItemTagCreate,
    AssetItemTagCreateResponse,
    AssetItemTagDeleteResponse,
    AssetItemTagDetailResponse,
    AssetItemTagListResponse,
    AssetItemTagUpdate,
    AssetItemTagUpdateResponse,
    AssetItemUpdate,
    AssetItemUpdateResponse,
    AssetItemVideoCreateResponse,
    AssetItemYoutubeCreate,
    AssetItemYoutubeCreateResponse,
    AssetItemYoutubeDownloadDeleteResponse,
    AssetItemYoutubeDownloadRequest,
    AssetItemYoutubeDownloadRequestResponse,
    AssetItemYoutubeDownloadUpdate,
    AssetItemYoutubeDownloadUpdateResponse,
    RemoveTagResponse,
)
from fast_domain.assets.serializers import serialize_asset_item, serialize_asset_items, serialize_asset_tag
from fast_domain.assets.tag_names import normalize_asset_tag_names
from fast_domain.assets.services.asset_create_service import AssetCreateService
from fast_domain.assets.services.asset_delete_service import AsyncAssetDeleteService
from fast_domain.assets.services.asset_item_service import AssetItemService
from fast_domain.assets.services.image_validation import validate_image_bytes
from fast_domain.assets.services.asset_restore_service import AsyncAssetRestoreService
from fast_domain.assets.services.asset_tag_service import AssetTagService
from fast_domain.assets.services.youtube_download_service import (
    delete_youtube_download_files,
    reset_youtube_download_state,
    sanitize_download_error,
    YoutubeDownloadFileDeletionError,
)
from fast_domain.config import config as fast_domain_config
from fast_domain.endpoints import create_endpoint
from fast_domain.dependencies import pagination_params
from fast_domain.exceptions import (
    DuplicateResourceError,
    FileServiceError,
    ResourceNotFoundError,
    ServiceError,
    ValidationError,
)
from fast_domain.files import file_upload_service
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
media_router = APIRouter(prefix="/media", tags=["media"])


def parse_meta_field(meta: str) -> dict:
    """Parse multipart `meta` payload as a JSON object string."""
    try:
        parsed = json.loads(meta) if meta else {}
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="meta must be a JSON object string") from exc
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=400, detail="meta must be a JSON object string")
    return parsed


def raise_http_from_service_exception(exc: Exception) -> None:
    """Convert service-layer exceptions into HTTP exceptions."""
    if isinstance(exc, ResourceNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, (ValidationError, DuplicateResourceError, FileServiceError, ValueError)):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if isinstance(exc, ServiceError):
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    raise exc


def item_response(item: dict) -> dict:
    return {"item": item}


def list_response(items: list[dict], *, total: int | None = None) -> dict:
    return {"items": items, "total": total}


def message_item_response(message: str, item: dict) -> dict:
    return {"message": message, "item": item}


def _image_extension_for_format(img_format: str, *, default: str) -> str:
    return {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}.get(img_format, default)


async def create_asset_response(asset_type: str, session: AsyncSession, **kwargs) -> dict:
    """Create an asset and return a serialized response body."""
    try:
        service = AssetCreateService(session=session)
        return item_response(await service.create_asset_detail(asset_type=asset_type, **kwargs))
    except Exception as exc:
        raise_http_from_service_exception(exc)


async def _upload_image_subresource(
    *,
    item_id: int,
    file: UploadFile,
    session: AsyncSession,
    expected_type: AssetType,
    detail_attr: str,
    not_found_detail: str,
    storage_path_attr: str,
    status_attr: str,
    synced_at_attr: str,
    manual_status_value: Any,
    allowed_formats: list[str],
    max_size: int,
    group: str,
    filename_factory: Callable[[Any, str], str],
    default_ext: str,
) -> dict:
    asset, detail = await _get_typed_asset_or_404(
        item_id=item_id,
        session=session,
        expected_type=expected_type,
        detail_attr=detail_attr,
        not_found_detail=not_found_detail,
    )
    service = AssetItemService(session=session)

    contents = await file.read()
    if len(contents) > max_size:
        raise HTTPException(
            status_code=400,
            detail=f"File size exceeds maximum of {max_size} bytes",
        )

    try:
        img_format, _ = validate_image_bytes(contents, allowed_formats=allowed_formats)
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    existing_path = getattr(detail, storage_path_attr)
    if existing_path:
        try:
            file_upload_service.delete_file(existing_path)
        except Exception:
            pass

    ext = _image_extension_for_format(img_format, default=default_ext)
    file_info = await file_upload_service.upload_file(
        contents,
        upload_kind="asset",
        group=group,
        filename=filename_factory(detail, ext),
    )

    setattr(detail, storage_path_attr, file_info["relative_path"])
    setattr(detail, status_attr, manual_status_value)
    setattr(detail, synced_at_attr, datetime.now(timezone.utc))
    await session.commit()
    asset = await service.get_asset_by_id(
        item_id,
        options=AssetItemRepository.detail_load_options(),
    )

    return item_response(serialize_asset_item(asset))


async def _delete_image_subresource(
    *,
    item_id: int,
    session: AsyncSession,
    expected_type: AssetType,
    detail_attr: str,
    not_found_detail: str,
    storage_path_attr: str,
    status_attr: str,
    synced_at_attr: str,
    none_status_value: Any,
) -> dict:
    asset, detail = await _get_typed_asset_or_404(
        item_id=item_id,
        session=session,
        expected_type=expected_type,
        detail_attr=detail_attr,
        not_found_detail=not_found_detail,
    )
    service = AssetItemService(session=session)

    existing_path = getattr(detail, storage_path_attr)
    if existing_path:
        try:
            file_upload_service.delete_file(existing_path)
        except Exception:
            pass

    setattr(detail, storage_path_attr, None)
    setattr(detail, status_attr, none_status_value)
    setattr(detail, synced_at_attr, None)
    await session.commit()
    asset = await service.get_asset_by_id(
        item_id,
        options=AssetItemRepository.detail_load_options(),
    )

    return item_response(serialize_asset_item(asset))


def asset_filter_params(
    q: Optional[str] = Query(None, description="Filter by title or note"),
    type: Optional[AssetType] = Query(None, description="Filter by asset type"),
    source: Optional[str] = Query(None, description="Filter by registration origin"),
    tags: Optional[list[str]] = Query(
        None,
        description=(
            "Repeated tag names. Multiple values use OR semantics. Matching is "
            "case-insensitive according to the asset tag normalization rule. "
            "Assets are de-duplicated by asset id before pagination, and total "
            "is the de-duplicated count before offset/limit."
        ),
    ),
):
    raw_tags = [tag for tag in tags or [] if tag and tag.strip()]
    try:
        normalized_tags = normalize_asset_tag_names(raw_tags) if raw_tags else []
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return AssetItemFilterParams(
        q=q,
        type=type,
        source=source,
        tags=normalized_tags or None,
    )


def _ensure_asset_media_access(asset, current_user: User | None) -> None:
    if asset.visibility == AssetVisibility.PUBLIC:
        return
    if current_user is None or not current_user.is_active:
        raise HTTPException(status_code=401, detail="Not authenticated")
    if asset.visibility == AssetVisibility.AUTHENTICATED:
        return
    if asset.visibility == AssetVisibility.ADMIN and current_user.has_role("admin"):
        return
    raise HTTPException(status_code=403, detail="Insufficient permissions")


def _asset_media_headers(visibility: AssetVisibility) -> dict[str, str]:
    cache_control = (
        "public, max-age=3600"
        if visibility == AssetVisibility.PUBLIC
        else "private, no-store"
    )
    return {
        "Cache-Control": cache_control,
        "Vary": "Origin, Cookie",
    }


async def _get_typed_asset_or_404(
    *,
    item_id: int,
    session: AsyncSession,
    expected_type: AssetType,
    detail_attr: str,
    not_found_detail: str,
):
    service = AssetItemService(session=session)
    asset = await service.get_asset_by_id(
        item_id,
        options=AssetItemRepository.type_detail_load_options(expected_type),
    )
    detail = getattr(asset, detail_attr, None) if asset is not None else None
    if asset is None or asset.type != expected_type or detail is None:
        raise HTTPException(status_code=404, detail=not_found_detail)
    return asset, detail


async def _get_youtube_asset_or_404(
    *,
    item_id: int,
    session: AsyncSession,
    not_found_detail: str = "YouTube asset not found",
):
    return await _get_typed_asset_or_404(
        item_id=item_id,
        session=session,
        expected_type=AssetType.YOUTUBE,
        detail_attr="youtube",
        not_found_detail=not_found_detail,
    )


@media_router.get("/assets/{item_id}")
async def serve_asset_media(
    item_id: int,
    current_user: User | None = Depends(get_optional_user),
    session: AsyncSession = Depends(get_async_db_session),
) -> FileResponse:
    service = AssetItemService(session=session)
    asset = await service.get_asset_by_id(item_id)
    if asset is None or asset.type not in {AssetType.AUDIO, AssetType.VIDEO, AssetType.IMAGE}:
        raise HTTPException(status_code=404, detail="Asset media not found")
    if not asset.storage_path:
        raise HTTPException(status_code=404, detail="Asset media not found")

    _ensure_asset_media_access(asset, current_user)

    full_path = _resolve_and_validate_file_path(asset.storage_path)
    return FileResponse(full_path, headers=_asset_media_headers(asset.visibility))


def _resolve_and_validate_file_path(storage_path: str) -> Path:
    """Resolve a storage path and validate it exists within upload root."""
    upload_root_str = fast_domain_config.files.resolve_upload_path(fast_domain_config.data_path)
    if upload_root_str is None:
        raise HTTPException(status_code=500, detail="Upload path is not configured")

    upload_root = Path(upload_root_str)
    full_path = fast_domain_config.files.resolve_storage_path(
        fast_domain_config.data_path,
        storage_path,
    )
    try:
        full_path.resolve().relative_to(upload_root.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="Access denied") from exc

    if not full_path.exists() or not full_path.is_file():
        raise HTTPException(status_code=404, detail="File not found")

    return full_path


@media_router.get("/assets/{item_id}/thumbnail")
async def serve_asset_thumbnail(
    item_id: int,
    current_user: User | None = Depends(get_optional_user),
    session: AsyncSession = Depends(get_async_db_session),
) -> FileResponse:
    """Serve a YouTube asset's thumbnail image."""
    asset, youtube = await _get_youtube_asset_or_404(
        item_id=item_id,
        session=session,
        not_found_detail="Asset not found",
    )
    if not youtube.thumbnail_storage_path:
        raise HTTPException(status_code=404, detail="Thumbnail not found")

    _ensure_asset_media_access(asset, current_user)

    full_path = _resolve_and_validate_file_path(youtube.thumbnail_storage_path)
    return FileResponse(full_path, headers=_asset_media_headers(asset.visibility))


async def _serve_youtube_download_file(
    *,
    item_id: int,
    storage_path_attr: str,
    current_user: User | None,
    session: AsyncSession,
) -> FileResponse:
    asset, youtube = await _get_youtube_asset_or_404(
        item_id=item_id,
        session=session,
        not_found_detail="Asset not found",
    )

    storage_path = getattr(youtube, storage_path_attr)
    if not storage_path:
        raise HTTPException(status_code=404, detail="Download not found")

    _ensure_asset_media_access(asset, current_user)

    full_path = _resolve_and_validate_file_path(storage_path)
    media_type, _ = mimetypes.guess_type(full_path.name)
    return FileResponse(
        full_path,
        headers=_asset_media_headers(asset.visibility),
        media_type=media_type or "application/octet-stream",
    )


@media_router.get("/assets/{item_id}/download")
async def serve_youtube_download(
    item_id: int,
    current_user: User | None = Depends(get_optional_user),
    session: AsyncSession = Depends(get_async_db_session),
) -> FileResponse:
    """Serve a YouTube asset's combined downloaded file."""
    return await _serve_youtube_download_file(
        item_id=item_id,
        storage_path_attr="download_storage_path",
        current_user=current_user,
        session=session,
    )


@media_router.get("/assets/{item_id}/download/audio")
async def serve_youtube_download_audio(
    item_id: int,
    current_user: User | None = Depends(get_optional_user),
    session: AsyncSession = Depends(get_async_db_session),
) -> FileResponse:
    """Serve a YouTube asset's audio-only downloaded file."""
    return await _serve_youtube_download_file(
        item_id=item_id,
        storage_path_attr="download_audio_storage_path",
        current_user=current_user,
        session=session,
    )


@media_router.get("/assets/{item_id}/download/video")
async def serve_youtube_download_video(
    item_id: int,
    current_user: User | None = Depends(get_optional_user),
    session: AsyncSession = Depends(get_async_db_session),
) -> FileResponse:
    """Serve a YouTube asset's video-only downloaded file."""
    return await _serve_youtube_download_file(
        item_id=item_id,
        storage_path_attr="download_video_storage_path",
        current_user=current_user,
        session=session,
    )


@media_router.get("/assets/{item_id}/screenshot")
async def serve_asset_screenshot(
    item_id: int,
    current_user: User | None = Depends(get_optional_user),
    session: AsyncSession = Depends(get_async_db_session),
) -> FileResponse:
    """Serve a Link asset's screenshot image."""
    asset, link = await _get_typed_asset_or_404(
        item_id=item_id,
        session=session,
        expected_type=AssetType.LINK,
        detail_attr="link",
        not_found_detail="Asset not found",
    )
    if not link.screenshot_storage_path:
        raise HTTPException(status_code=404, detail="Screenshot not found")

    _ensure_asset_media_access(asset, current_user)

    full_path = _resolve_and_validate_file_path(link.screenshot_storage_path)
    return FileResponse(full_path, headers=_asset_media_headers(asset.visibility))


@router.get("/items", response_model=AssetItemListResponse)
async def read_asset_items(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(AssetItemRepository)),
    filter_params: AssetItemFilterParams = Depends(asset_filter_params),
    deleted_only: bool = Query(False, description="Return only soft-deleted assets"),
    session: AsyncSession = Depends(get_async_db_session),
):
    """List asset items."""
    repo = AssetItemRepository(session=session)
    filters = repo._build_filters(filter_params)
    find_options = {**pagination, **order_params}
    if deleted_only:
        filters.append(repo.model.deleted_at.is_not(None))
        find_options["include_deleted"] = True
    total = await repo.count(
        filters=filters or None,
        include_deleted=find_options.get("include_deleted", False),
    )
    records = await repo.find(
        filters=filters or None,
        options=AssetItemRepository.detail_load_options(),
        **find_options,
    )
    return list_response(serialize_asset_items(records), total=total)


@router.get("/sources", response_model=AssetSourceListResponse)
async def read_asset_sources(
    session: AsyncSession = Depends(get_async_db_session),
):
    """List active asset registration sources for client-side filters."""
    repo = AssetItemRepository(session=session)
    source_counts = await repo.list_source_counts()
    return {
        "items": [
            {
                "value": source,
                "count": count,
            }
            for source, count in source_counts
        ]
    }


@router.get("/items/{item_id}", response_model=AssetItemDetailResponse)
async def read_asset_item(item_id: int, session: AsyncSession = Depends(get_async_db_session)):
    """Read one asset item."""
    service = AssetItemService(session=session)

    try:
        return item_response(await service.get_asset_detail(item_id))
    except Exception as exc:
        raise_http_from_service_exception(exc)


@router.put("/items/{item_id}", response_model=AssetItemUpdateResponse)
@router.patch("/items/{item_id}", response_model=AssetItemUpdateResponse)
async def update_asset_item(
    item_id: int,
    model_update: AssetItemUpdate,
    session: AsyncSession = Depends(get_async_db_session),
):
    """Update user-editable common asset fields."""
    service = AssetItemService(session=session)

    try:
        asset = await service.update_asset(item_id, model_update)
        return item_response(serialize_asset_item(asset))
    except Exception as exc:
        raise_http_from_service_exception(exc)


@router.delete("/items/{item_id}", response_model=AssetItemDeleteResponse)
async def delete_asset_item(item_id: int, session: AsyncSession = Depends(get_async_db_session)):
    """Soft-delete an asset item and run optional project-side cleanup."""
    service = AssetItemService(session=session)
    relation_cleanup = fast_domain_config.assets.soft_delete_relation_cleanup

    try:
        delete_service = AsyncAssetDeleteService(
            session=session,
            relation_cleanup=(
                (lambda asset_id: relation_cleanup(session, asset_id))
                if relation_cleanup is not None
                else None
            ),
        )
        deleted_item = await delete_service.soft_delete_asset(item_id)
    except Exception as exc:
        raise_http_from_service_exception(exc)

    if not deleted_item:
        raise HTTPException(status_code=404, detail="Asset item not found")

    return message_item_response("Asset item deleted successfully", serialize_asset_item(deleted_item))


@router.post("/items/{item_id}/restore", response_model=AssetItemRestoreResponse)
async def restore_asset_item(item_id: int, session: AsyncSession = Depends(get_async_db_session)):
    """Restore a soft-deleted asset item."""
    try:
        restore_service = AsyncAssetRestoreService(session=session)
        result = await restore_service.restore_asset(item_id)
    except Exception as exc:
        raise_http_from_service_exception(exc)

    if result.status == "not_found":
        raise HTTPException(status_code=404, detail="Asset item not found")
    if result.status == "skipped_not_deleted":
        raise HTTPException(status_code=400, detail="Asset item is not deleted")

    return message_item_response("Asset item restored successfully", serialize_asset_item(result.asset))


@router.post("/audios", response_model=AssetItemAudioCreateResponse)
async def create_asset_item_audio(
    file: UploadFile = File(...),
    title: Optional[str] = Form(None),
    group: str = Form("general"),
    duration_ms: int = Form(0),
    note: str = Form(""),
    meta: str = Form("{}"),
    visibility: AssetVisibility = Form(AssetVisibility.AUTHENTICATED),
    session: AsyncSession = Depends(get_async_db_session),
):
    """Upload an audio file using the generic assets flow."""
    return await create_asset_response(
        asset_type="audio",
        session=session,
        title=title,
        note=note,
        metadata=parse_meta_field(meta),
        file=file,
        group=group,
        duration_ms=duration_ms,
        visibility=visibility,
        source="admin",
    )


@router.post("/videos", response_model=AssetItemVideoCreateResponse)
async def create_asset_item_video(
    file: UploadFile = File(...),
    title: Optional[str] = Form(None),
    group: str = Form("general"),
    width: int = Form(0),
    height: int = Form(0),
    fps: int = Form(0),
    duration_ms: int = Form(0),
    codec: str = Form(""),
    note: str = Form(""),
    meta: str = Form("{}"),
    visibility: AssetVisibility = Form(AssetVisibility.AUTHENTICATED),
    session: AsyncSession = Depends(get_async_db_session),
):
    """Upload a video file using the generic assets flow."""
    return await create_asset_response(
        asset_type="video",
        session=session,
        title=title,
        note=note,
        metadata=parse_meta_field(meta),
        file=file,
        group=group,
        width=width,
        height=height,
        fps=fps,
        duration_ms=duration_ms,
        codec=codec,
        visibility=visibility,
        source="admin",
    )


@router.post("/images", response_model=AssetItemImageCreateResponse)
async def create_asset_item_image(
    file: UploadFile = File(...),
    title: Optional[str] = Form(None),
    group: str = Form("general"),
    width: int = Form(0),
    height: int = Form(0),
    note: str = Form(""),
    meta: str = Form("{}"),
    visibility: AssetVisibility = Form(AssetVisibility.AUTHENTICATED),
    session: AsyncSession = Depends(get_async_db_session),
):
    """Upload an image file. Zero width or height triggers auto-detection."""
    return await create_asset_response(
        asset_type="image",
        session=session,
        title=title,
        note=note,
        metadata=parse_meta_field(meta),
        file=file,
        group=group,
        width=width,
        height=height,
        visibility=visibility,
        source="admin",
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


@router.patch("/youtubes/{item_id}/download", response_model=AssetItemYoutubeDownloadUpdateResponse)
async def update_youtube_download_settings(
    item_id: int,
    payload: AssetItemYoutubeDownloadUpdate,
    session: AsyncSession = Depends(get_async_db_session),
):
    """Update download settings for a YouTube asset."""
    service = AssetItemService(session=session)
    _, youtube = await _get_youtube_asset_or_404(
        item_id=item_id,
        session=session,
    )

    if payload.download_requested is not None:
        if payload.download_requested is False:
            await _cancel_youtube_download_request_if_queued(youtube)
        youtube.download_requested = payload.download_requested
    if payload.download_mode is not None:
        youtube.download_mode = payload.download_mode

    await session.commit()
    asset = await service.get_asset_by_id(
        item_id,
        options=AssetItemRepository.detail_load_options(),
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
    asset, youtube = await _get_youtube_asset_or_404(
        item_id=item_id,
        session=session,
    )
    if youtube.download_status in {
        YoutubeDownloadStatus.QUEUED,
        YoutubeDownloadStatus.PROCESSING,
    }:
        raise HTTPException(
            status_code=409,
            detail="YouTube download is already queued or processing",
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
            "assets.youtube.download",
            asset_ids=str(item_id),
            force=False,
        )
    except (TaskNotFoundError, TaskNotApiEnabledError, TaskRegistryNotReadyError) as exc:
        await _mark_youtube_download_enqueue_failed(session, item_id, exc)
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        await _mark_youtube_download_enqueue_failed(session, item_id, exc)
        raise HTTPException(
            status_code=503,
            detail=f"Failed to enqueue YouTube download: {exc}",
        ) from exc

    await session.refresh(asset.youtube)
    asset.youtube.download_task_log_id = int(enqueue_result["task_log_id"])
    asset.youtube.download_arq_job_id = enqueue_result.get("arq_job_id") or None
    if asset.youtube.download_status == YoutubeDownloadStatus.NONE:
        asset.youtube.download_status = YoutubeDownloadStatus.QUEUED
    await session.commit()

    asset = await service.get_asset_by_id(
        item_id,
        options=AssetItemRepository.detail_load_options(),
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
    item_id: int,
    session: AsyncSession = Depends(get_async_db_session),
):
    """Delete downloaded media files owned by a YouTube asset."""
    service = AssetItemService(session=session)
    _, youtube = await _get_youtube_asset_or_404(
        item_id=item_id,
        session=session,
    )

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
        item_id,
        options=AssetItemRepository.detail_load_options(),
    )
    return {
        "item": serialize_asset_item(asset),
        "file_deleted": file_deleted,
        "status": "deleted",
    }


async def _mark_youtube_download_enqueue_failed(
    session: AsyncSession,
    item_id: int,
    exc: Exception,
) -> None:
    try:
        _, youtube = await _get_youtube_asset_or_404(
            item_id=item_id,
            session=session,
        )
    except HTTPException:
        return
    youtube.download_status = YoutubeDownloadStatus.FAILED
    youtube.download_error = sanitize_download_error(f"Failed to enqueue YouTube download: {exc}")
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

    redis = await get_redis_pool()
    return await Job(arq_job_id, redis).abort(timeout=1)


@router.put("/youtubes/{item_id}/thumbnail")
async def upload_youtube_thumbnail(
    item_id: int,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_async_db_session),
):
    """Upload or replace a YouTube asset's thumbnail image."""
    return await _upload_image_subresource(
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
    item_id: int,
    session: AsyncSession = Depends(get_async_db_session),
):
    """Delete a YouTube asset's thumbnail file."""
    return await _delete_image_subresource(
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


@router.post("/links", response_model=AssetItemLinkCreateResponse)
async def create_asset_item_link(
    request: AssetItemLinkCreate,
    session: AsyncSession = Depends(get_async_db_session),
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
    return await _upload_image_subresource(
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
        filename_factory=lambda _link, ext: f"link_screenshot_{item_id}{ext}",
        default_ext=".png",
    )


@router.delete("/links/{item_id}/screenshot")
async def delete_link_screenshot(
    item_id: int,
    session: AsyncSession = Depends(get_async_db_session),
):
    """Delete a Link asset's screenshot file."""
    return await _delete_image_subresource(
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


def tag_filter_params(
    name: Optional[str] = Query(None, description="Filter by tag name"),
):
    return AssetItemTagFilterParams(name=name)


@router.get("/tags", response_model=AssetItemTagListResponse)
async def read_tags(
    pagination: dict = Depends(pagination_params),
    order_params: dict = Depends(build_order_by_query_depends(AssetItemTagRepository)),
    filter_params: AssetItemTagFilterParams = Depends(tag_filter_params),
    session: AsyncSession = Depends(get_async_db_session),
):
    """List tags."""
    repo = AssetItemTagRepository(session=session)
    records = await repo.find(params=filter_params, **pagination, **order_params)
    return list_response([serialize_asset_tag(record) for record in records])


@router.get("/tags/{tag_id}", response_model=AssetItemTagDetailResponse)
async def read_tag(tag_id: int, session: AsyncSession = Depends(get_async_db_session)):
    """Read one tag."""
    tag_service = AssetTagService(session=session)

    try:
        return item_response(await tag_service.get_tag_detail(tag_id))
    except Exception as exc:
        raise_http_from_service_exception(exc)


@router.post("/tags", response_model=AssetItemTagCreateResponse)
@create_endpoint(AssetItemTagRepository, unique_fields=["name"])
async def create_tag(payload: AssetItemTagCreate, session: AsyncSession = Depends(get_async_db_session)):
    """Create a tag."""
    pass


@router.put("/tags/{tag_id}", response_model=AssetItemTagUpdateResponse)
@router.patch("/tags/{tag_id}", response_model=AssetItemTagUpdateResponse)
async def update_tag(
    tag_id: int,
    payload: AssetItemTagUpdate,
    session: AsyncSession = Depends(get_async_db_session),
):
    """Update a tag."""
    tag_service = AssetTagService(session=session)

    try:
        return item_response(await tag_service.update_tag(tag_id, name=payload.name))
    except Exception as exc:
        raise_http_from_service_exception(exc)


@router.delete("/tags/{tag_id}", response_model=AssetItemTagDeleteResponse)
async def delete_tag(tag_id: int, session: AsyncSession = Depends(get_async_db_session)):
    """Delete a tag."""
    tag_service = AssetTagService(session=session)

    try:
        tag = await tag_service.delete_tag(tag_id)
        return message_item_response("Tag deleted successfully", tag)
    except Exception as exc:
        raise_http_from_service_exception(exc)


@router.post("/items/{item_id}/tags", response_model=AddTagsResponse)
async def add_tags_to_asset(
    item_id: int,
    payload: AddTagsRequest,
    session: AsyncSession = Depends(get_async_db_session),
):
    """Add tags to an asset, creating missing tags when needed."""
    tag_service = AssetTagService(session=session)

    try:
        result = await tag_service.add_tags(item_id, payload.tag_names)
        return {
            "message": f"Added {result['added_count']} tag(s) to asset",
            "added_tags": result["added_tags"],
            "item": result["asset"],
        }
    except Exception as exc:
        raise_http_from_service_exception(exc)


@router.post("/tags/bulk-remove", response_model=BulkAssetTagMutationResponse)
async def bulk_remove_tags_from_assets(
    payload: BulkRemoveAssetTagsRequest,
    session: AsyncSession = Depends(get_async_db_session),
):
    """Remove tag associations across multiple assets with partial success."""
    tag_service = AssetTagService(session=session)

    try:
        pairs = [pair.model_dump() for pair in payload.pairs]
        return await tag_service.bulk_remove_tags(pairs)
    except Exception as exc:
        raise_http_from_service_exception(exc)


@router.delete("/items/{item_id}/tags/{tag_id}", response_model=RemoveTagResponse)
async def remove_tag_from_asset(
    item_id: int,
    tag_id: int,
    session: AsyncSession = Depends(get_async_db_session),
):
    """Remove one tag from an asset."""
    tag_service = AssetTagService(session=session)

    try:
        result = await tag_service.remove_tag(item_id, tag_id)
        return message_item_response("Tag removed from asset successfully", result["asset"])
    except Exception as exc:
        raise_http_from_service_exception(exc)
