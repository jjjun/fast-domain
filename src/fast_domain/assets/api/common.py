import asyncio
from datetime import datetime, timezone
from typing import Any, Callable

from fastapi import HTTPException, UploadFile
from repom import NulByteError
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.assets.models.asset_item import AssetType
from fast_domain.assets.repositories.asset_item import AssetItemRepository
from fast_domain.assets.serializers import serialize_asset_item
from fast_domain.assets.services.asset_create_service import AssetCreateService
from fast_domain.assets.services.asset_item_service import AssetItemService
from fast_domain.assets.services.image_validation import validate_image_path
from fast_domain.exception_handlers import merge_exception_status_codes
from fast_domain.exceptions import (
    DuplicateResourceError,
    FileServiceError,
    ServiceError,
    ValidationError,
)
from fast_domain.files import file_upload_service

# Overrides on top of `exception_handlers.DEFAULT_EXCEPTION_STATUS_CODES`: this
# API kept 400 for `DuplicateResourceError`, `FileServiceError`, and bare
# `ValueError` before the two mappers were unified, and nothing depends on
# changing them, so they stay put. `ValidationError` is deliberately *not*
# overridden here, adopting the shared table's 422 instead of the 400 this
# mapper used to return; nothing else in the table conflicts with prior
# behavior for the exception types actually raised through this API.
_ASSETS_EXCEPTION_STATUS_CODES = merge_exception_status_codes(
    {
        DuplicateResourceError: 400,
        FileServiceError: 400,
        ValueError: 400,
    }
)


def raise_http_from_service_exception(exc: Exception) -> None:
    """Convert service-layer exceptions into HTTP exceptions."""
    if isinstance(exc, NulByteError):
        raise exc
    for exception_type in type(exc).__mro__:
        if exception_type in _ASSETS_EXCEPTION_STATUS_CODES:
            raise HTTPException(
                status_code=_ASSETS_EXCEPTION_STATUS_CODES[exception_type],
                detail=str(exc),
            ) from exc
    if isinstance(exc, ServiceError):
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    raise exc


def item_response(item: dict) -> dict:
    return {"item": item}


def list_response(items: list[dict], *, total: int | None = None) -> dict:
    return {"items": items, "total": total}


def message_item_response(message: str, item: dict) -> dict:
    return {"message": message, "item": item}


async def create_asset_response(
    asset_type: str, session: AsyncSession, **kwargs
) -> dict:
    """Create an asset and return a serialized response body."""
    try:
        service = AssetCreateService(session=session)
        return item_response(
            await service.create_asset_detail(asset_type=asset_type, **kwargs)
        )
    except Exception as exc:
        raise_http_from_service_exception(exc)


def _image_extension_for_format(img_format: str, *, default: str) -> str:
    return {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}.get(img_format, default)


async def get_typed_asset_or_404(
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


async def upload_image_subresource(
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
    asset, detail = await get_typed_asset_or_404(
        item_id=item_id,
        session=session,
        expected_type=expected_type,
        detail_attr=detail_attr,
        not_found_detail=not_found_detail,
    )
    service = AssetItemService(session=session)
    staged = None
    file_info = None
    try:
        try:
            staged = await file_upload_service.stage_upload(
                file,
                upload_kind="asset",
                group=group,
                max_size=max_size,
            )
            img_format, _ = await asyncio.to_thread(
                validate_image_path, staged.path, allowed_formats=allowed_formats
            )
        except ValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise_http_from_service_exception(exc)
        ext = _image_extension_for_format(img_format, default=default_ext)
        file_info = await file_upload_service.commit_staged_upload(
            staged,
            upload_kind="asset",
            group=group,
            filename=filename_factory(detail, ext),
        )
        existing_path = getattr(detail, storage_path_attr)
        setattr(detail, storage_path_attr, file_info["relative_path"])
        setattr(detail, status_attr, manual_status_value)
        setattr(detail, synced_at_attr, datetime.now(timezone.utc))
        await session.commit()
    except Exception:
        if file_info is not None:
            try:
                file_upload_service.delete_file(file_info["file_path"])
            except Exception:
                pass
        raise
    finally:
        if staged is not None:
            await file_upload_service.discard_staged_upload(staged)
    if existing_path:
        try:
            file_upload_service.delete_file(existing_path)
        except Exception:
            pass
    asset = await service.get_asset_by_id(
        item_id, options=AssetItemRepository.detail_load_options()
    )
    return item_response(serialize_asset_item(asset))


async def delete_image_subresource(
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
    asset, detail = await get_typed_asset_or_404(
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
        item_id, options=AssetItemRepository.detail_load_options()
    )
    return item_response(serialize_asset_item(asset))
