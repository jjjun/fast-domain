import asyncio
from datetime import datetime, timezone
from typing import Any, Callable

from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.assets.models.asset_item import AssetType
from fast_domain.assets.repositories.asset_item import AssetItemRepository
from fast_domain.assets.serializers import serialize_asset_item
from fast_domain.assets.services.asset_item_service import AssetItemService
from fast_domain.assets.services.image_validation import validate_image_path
from fast_domain.exceptions import ResourceNotFoundError
from fast_domain.files import file_upload_service


def _image_extension_for_format(img_format: str, *, default: str) -> str:
    return {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}.get(img_format, default)


class AssetImageSubresourceService:
    """Upload/delete transactions for asset image subresources (thumbnails, screenshots)."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.asset_item_service = AssetItemService(session=session)

    async def _get_typed_asset(
        self,
        *,
        item_id: int,
        expected_type: AssetType,
        detail_attr: str,
        not_found_detail: str,
    ):
        asset = await self.asset_item_service.get_asset_by_id(
            item_id,
            options=AssetItemRepository.type_detail_load_options(expected_type),
        )
        detail = getattr(asset, detail_attr, None) if asset is not None else None
        if asset is None or asset.type != expected_type or detail is None:
            raise ResourceNotFoundError(not_found_detail)
        return asset, detail

    async def upload_image_subresource(
        self,
        *,
        item_id: int,
        file: UploadFile,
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
        asset, detail = await self._get_typed_asset(
            item_id=item_id,
            expected_type=expected_type,
            detail_attr=detail_attr,
            not_found_detail=not_found_detail,
        )
        staged = None
        file_info = None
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
            await self.session.commit()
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
        asset = await self.asset_item_service.get_asset_by_id(
            item_id, options=AssetItemRepository.detail_load_options()
        )
        return serialize_asset_item(asset)

    async def delete_image_subresource(
        self,
        *,
        item_id: int,
        expected_type: AssetType,
        detail_attr: str,
        not_found_detail: str,
        storage_path_attr: str,
        status_attr: str,
        synced_at_attr: str,
        none_status_value: Any,
    ) -> dict:
        asset, detail = await self._get_typed_asset(
            item_id=item_id,
            expected_type=expected_type,
            detail_attr=detail_attr,
            not_found_detail=not_found_detail,
        )
        existing_path = getattr(detail, storage_path_attr)
        if existing_path:
            try:
                file_upload_service.delete_file(existing_path)
            except Exception:
                pass
        setattr(detail, storage_path_attr, None)
        setattr(detail, status_attr, none_status_value)
        setattr(detail, synced_at_attr, None)
        await self.session.commit()
        asset = await self.asset_item_service.get_asset_by_id(
            item_id, options=AssetItemRepository.detail_load_options()
        )
        return serialize_asset_item(asset)
