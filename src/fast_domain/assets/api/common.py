from typing import Any, Callable

from fastapi import HTTPException, UploadFile
from repom import NulByteError
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.assets.models.asset_item import AssetType
from fast_domain.assets.repositories.asset_item import AssetItemRepository
from fast_domain.assets.services.asset_create_service import AssetCreateService
from fast_domain.assets.services.asset_image_subresource_service import (
    AssetImageSubresourceService,
)
from fast_domain.assets.services.asset_item_service import AssetItemService
from fast_domain.exception_handlers import merge_exception_status_codes
from fast_domain.exceptions import (
    AuthenticationRequiredError,
    DuplicateResourceError,
    FileServiceError,
    ServiceError,
    ValidationError,
)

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
        AuthenticationRequiredError: 401,
    }
)


def raise_http_from_service_exception(exc: Exception) -> None:
    """Convert service-layer exceptions into HTTP exceptions."""
    if isinstance(exc, NulByteError):
        raise exc
    for exception_type in type(exc).__mro__:
        if exception_type in _ASSETS_EXCEPTION_STATUS_CODES:
            detail = str(exc)
            if _ASSETS_EXCEPTION_STATUS_CODES[exception_type] == 500:
                detail = "Internal asset service error"
            raise HTTPException(
                status_code=_ASSETS_EXCEPTION_STATUS_CODES[exception_type],
                detail=detail,
            ) from exc
    if isinstance(exc, ServiceError):
        raise HTTPException(
            status_code=500, detail="Internal asset service error"
        ) from exc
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


async def get_asset_or_404(
    *,
    item_id: int,
    session: AsyncSession,
    expected_type: AssetType,
    not_found_detail: str,
):
    """Load an asset with the ``expected_type`` detail row, 404 only if missing.

    The type is not checked here: a caller that gates on visibility must do so
    before ``get_typed_detail_or_404``, so a type mismatch is not disclosed to
    callers who may not read the asset.
    """
    service = AssetItemService(session=session)
    asset = await service.get_asset_by_id(
        item_id,
        options=AssetItemRepository.type_detail_load_options(expected_type),
    )
    if asset is None:
        raise HTTPException(status_code=404, detail=not_found_detail)
    return asset


def get_typed_detail_or_404(
    asset,
    *,
    expected_type: AssetType,
    detail_attr: str,
    not_found_detail: str,
):
    detail = getattr(asset, detail_attr, None)
    if asset.type != expected_type or detail is None:
        raise HTTPException(status_code=404, detail=not_found_detail)
    return detail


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
) -> dict:
    try:
        item = await AssetImageSubresourceService(session=session).upload_image_subresource(
            item_id=item_id,
            file=file,
            expected_type=expected_type,
            detail_attr=detail_attr,
            not_found_detail=not_found_detail,
            storage_path_attr=storage_path_attr,
            status_attr=status_attr,
            synced_at_attr=synced_at_attr,
            manual_status_value=manual_status_value,
            allowed_formats=allowed_formats,
            max_size=max_size,
            group=group,
            filename_factory=filename_factory,
        )
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise_http_from_service_exception(exc)
    return item_response(item)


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
    try:
        item = await AssetImageSubresourceService(session=session).delete_image_subresource(
            item_id=item_id,
            expected_type=expected_type,
            detail_attr=detail_attr,
            not_found_detail=not_found_detail,
            storage_path_attr=storage_path_attr,
            status_attr=status_attr,
            synced_at_attr=synced_at_attr,
            none_status_value=none_status_value,
        )
    except Exception as exc:
        raise_http_from_service_exception(exc)
    return item_response(item)
