import mimetypes
from email.utils import parsedate_to_datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response
from repom.database import get_async_db_session
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.assets.api.common import (
    get_asset_or_404,
    get_typed_detail_or_404,
    raise_http_from_service_exception,
)
from fast_domain.assets.models.asset_item import AssetType, AssetVisibility
from fast_domain.assets.services.asset_image_subresource_service import (
    LINK_SCREENSHOT,
    YOUTUBE_THUMBNAIL,
    ImageSubresourceSpec,
)
from fast_domain.assets.services.asset_item_service import AssetItemService
from fast_domain.assets.services.asset_media_access import ensure_asset_media_access
from fast_domain.assets.services.youtube_download_cleanup import (
    YoutubeDownloadVariant,
    storage_path_for,
)
from fast_domain.auth.dependencies import get_optional_user_any_mount
from fast_domain.auth.models import User
from fast_domain.config import config as fast_domain_config

router = APIRouter(prefix="/media", tags=["media"])


def _ensure_asset_media_access(asset, current_user: User | None) -> None:
    try:
        ensure_asset_media_access(asset, current_user)
    except Exception as exc:
        raise_http_from_service_exception(exc)


async def _get_readable_typed_asset(
    *,
    item_id: int,
    session: AsyncSession,
    current_user: User | None,
    expected_type: AssetType,
    detail_attr: str,
):
    """Load a typed asset and its detail row for a caller allowed to read it.

    Visibility is checked right after the row is loaded and before the type or
    detail checks, so a caller who may not read the asset gets the same 401/403
    whatever its type or stored files.
    """
    asset = await get_asset_or_404(
        item_id=item_id,
        session=session,
        expected_type=expected_type,
        not_found_detail="Asset not found",
    )
    _ensure_asset_media_access(asset, current_user)
    detail = get_typed_detail_or_404(
        asset,
        expected_type=expected_type,
        detail_attr=detail_attr,
        not_found_detail="Asset not found",
    )
    return asset, detail


def _asset_media_headers(
    visibility: AssetVisibility, *, immutable: bool
) -> dict[str, str]:
    cache_control = (
        "public, max-age=3600"
        if visibility == AssetVisibility.PUBLIC
        else _authenticated_media_cache_control(immutable=immutable)
    )
    return {
        "Cache-Control": cache_control,
        "Vary": "Origin, Cookie",
        "X-Content-Type-Options": "nosniff",
    }


def _authenticated_media_cache_control(*, immutable: bool) -> str:
    cache_control = fast_domain_config.assets.authenticated_media_cache_control
    if immutable or _has_revalidation_directive(cache_control):
        return cache_control
    return "private, no-cache"


def _has_revalidation_directive(cache_control: str) -> bool:
    return any(
        directive.partition("=")[0].strip().lower() in {"no-cache", "no-store"}
        for directive in cache_control.split(",")
    )


def _is_not_modified(request: Request, response: FileResponse) -> bool:
    if_none_match = request.headers.get("if-none-match")
    if if_none_match is not None:
        etag = response.headers["etag"]
        return if_none_match == "*" or any(
            candidate.strip().removeprefix("W/") == etag
            for candidate in if_none_match.split(",")
        )

    if_modified_since = request.headers.get("if-modified-since")
    if if_modified_since is None:
        return False
    try:
        modified_since = parsedate_to_datetime(if_modified_since)
    except (TypeError, ValueError, IndexError, OverflowError):
        return False
    if modified_since.tzinfo is None:
        return False
    return int(response.stat_result.st_mtime) <= int(modified_since.timestamp())


def _asset_file_response(
    *,
    request: Request,
    path: Path,
    visibility: AssetVisibility,
    immutable: bool,
    media_type: str | None = None,
) -> Response:
    response = FileResponse(
        path,
        headers=_asset_media_headers(visibility, immutable=immutable),
        media_type=media_type,
        stat_result=path.stat(),
    )
    if not _is_not_modified(request, response):
        return response
    return Response(
        status_code=304,
        headers={
            header: response.headers[header]
            for header in (
                "cache-control",
                "vary",
                "etag",
                "last-modified",
                "x-content-type-options",
            )
        },
    )


def _resolve_and_validate_file_path(storage_path: str) -> Path:
    """Resolve a storage path and validate it exists within upload root."""
    upload_root_str = fast_domain_config.files.resolve_upload_path(
        fast_domain_config.data_path
    )
    if upload_root_str is None:
        raise HTTPException(status_code=500, detail="Upload path is not configured")
    upload_root = Path(upload_root_str)
    try:
        full_path = fast_domain_config.files.resolve_storage_path(
            fast_domain_config.data_path, storage_path
        )
        full_path.resolve().relative_to(upload_root.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="Access denied") from exc
    if not full_path.exists() or not full_path.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return full_path


@router.get("/assets/{item_id}")
async def serve_asset_media(
    item_id: int,
    request: Request,
    current_user: User | None = Depends(get_optional_user_any_mount),
    session: AsyncSession = Depends(get_async_db_session),
) -> Response:
    service = AssetItemService(session=session)
    asset = await service.get_asset_by_id(item_id)
    if asset is None:
        raise HTTPException(status_code=404, detail="Asset media not found")
    _ensure_asset_media_access(asset, current_user)
    if (
        asset.type not in {AssetType.AUDIO, AssetType.VIDEO, AssetType.IMAGE}
        or not asset.storage_path
    ):
        raise HTTPException(status_code=404, detail="Asset media not found")
    return _asset_file_response(
        request=request,
        path=_resolve_and_validate_file_path(asset.storage_path),
        visibility=asset.visibility,
        immutable=True,
    )


async def _serve_image_subresource(
    *,
    item_id: int,
    request: Request,
    spec: ImageSubresourceSpec,
    current_user: User | None,
    session: AsyncSession,
) -> Response:
    asset, detail = await _get_readable_typed_asset(
        item_id=item_id,
        session=session,
        current_user=current_user,
        expected_type=spec.expected_type,
        detail_attr=spec.detail_attr,
    )
    storage_path = getattr(detail, spec.storage_path_attr)
    if not storage_path:
        raise HTTPException(status_code=404, detail=spec.media_not_found_detail)
    return _asset_file_response(
        request=request,
        path=_resolve_and_validate_file_path(storage_path),
        visibility=asset.visibility,
        immutable=False,
    )


@router.get("/assets/{item_id}/thumbnail")
async def serve_asset_thumbnail(
    item_id: int,
    request: Request,
    current_user: User | None = Depends(get_optional_user_any_mount),
    session: AsyncSession = Depends(get_async_db_session),
) -> Response:
    """Serve a YouTube asset's thumbnail image."""
    return await _serve_image_subresource(
        item_id=item_id,
        request=request,
        spec=YOUTUBE_THUMBNAIL,
        current_user=current_user,
        session=session,
    )


async def _serve_youtube_download_file(
    *,
    item_id: int,
    request: Request,
    variant: YoutubeDownloadVariant,
    current_user: User | None,
    session: AsyncSession,
) -> Response:
    asset, youtube = await _get_readable_typed_asset(
        item_id=item_id,
        session=session,
        current_user=current_user,
        expected_type=AssetType.YOUTUBE,
        detail_attr="youtube",
    )
    storage_path = storage_path_for(youtube, variant)
    if not storage_path:
        raise HTTPException(status_code=404, detail="Download not found")
    full_path = _resolve_and_validate_file_path(storage_path)
    media_type, _ = mimetypes.guess_type(full_path.name)
    return _asset_file_response(
        request=request,
        path=full_path,
        visibility=asset.visibility,
        immutable=False,
        media_type=media_type or "application/octet-stream",
    )


@router.get("/assets/{item_id}/download")
async def serve_youtube_download(
    item_id: int,
    request: Request,
    current_user: User | None = Depends(get_optional_user_any_mount),
    session: AsyncSession = Depends(get_async_db_session),
) -> Response:
    """Serve a YouTube asset's combined downloaded file."""
    return await _serve_youtube_download_file(
        item_id=item_id,
        request=request,
        variant=YoutubeDownloadVariant.DOWNLOAD,
        current_user=current_user,
        session=session,
    )


@router.get("/assets/{item_id}/download/audio")
async def serve_youtube_download_audio(
    item_id: int,
    request: Request,
    current_user: User | None = Depends(get_optional_user_any_mount),
    session: AsyncSession = Depends(get_async_db_session),
) -> Response:
    """Serve a YouTube asset's audio-only downloaded file."""
    return await _serve_youtube_download_file(
        item_id=item_id,
        request=request,
        variant=YoutubeDownloadVariant.AUDIO,
        current_user=current_user,
        session=session,
    )


@router.get("/assets/{item_id}/download/video")
async def serve_youtube_download_video(
    item_id: int,
    request: Request,
    current_user: User | None = Depends(get_optional_user_any_mount),
    session: AsyncSession = Depends(get_async_db_session),
) -> Response:
    """Serve a YouTube asset's video-only downloaded file."""
    return await _serve_youtube_download_file(
        item_id=item_id,
        request=request,
        variant=YoutubeDownloadVariant.VIDEO,
        current_user=current_user,
        session=session,
    )


@router.get("/assets/{item_id}/screenshot")
async def serve_asset_screenshot(
    item_id: int,
    request: Request,
    current_user: User | None = Depends(get_optional_user_any_mount),
    session: AsyncSession = Depends(get_async_db_session),
) -> Response:
    """Serve a Link asset's screenshot image."""
    return await _serve_image_subresource(
        item_id=item_id,
        request=request,
        spec=LINK_SCREENSHOT,
        current_user=current_user,
        session=session,
    )
