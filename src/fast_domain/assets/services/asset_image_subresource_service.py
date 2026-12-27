import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable
from uuid import uuid4

from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.assets.models.asset_item import AssetType
from fast_domain.assets.models.asset_item_link import ScreenshotSyncStatus
from fast_domain.assets.models.asset_item_youtube import ThumbnailSyncStatus
from fast_domain.assets.repositories.asset_item import AssetItemRepository
from fast_domain.assets.serializers import serialize_asset_item
from fast_domain.assets.services.asset_item_service import AssetItemService
from fast_domain.assets.services.image_validation import (
    canonical_image_file_metadata,
    validate_image_path,
)
from fast_domain.config import config as fast_domain_config
from fast_domain.exceptions import ResourceNotFoundError
from fast_domain.files import file_upload_service


@dataclass(frozen=True)
class ImageSubresourceSpec:
    """The values that differ between the image subresources of an asset.

    A YouTube asset has a thumbnail and a link asset has a screenshot. Upload,
    delete and media delivery work the same way for both and read every value
    that differs from one of the two instances below.
    """

    # Asset type that has the subresource, and the attribute of the asset that
    # holds its detail row.
    expected_type: AssetType
    detail_attr: str
    # 404 detail of the upload and delete routes when the asset is missing,
    # soft-deleted or of another type.
    not_found_detail: str
    # 404 detail of the media route when the asset has no stored image.
    media_not_found_detail: str
    # Columns of the detail row that describe the stored image.
    storage_path_attr: str
    status_attr: str
    synced_at_attr: str
    # Sync status after an upload and after a delete.
    manual_status_value: Enum
    none_status_value: Enum
    # Names of the ``config.assets`` settings that limit an upload. Only the
    # names are kept here, so the values are read when an upload runs.
    allowed_formats_setting: str
    max_size_setting: str
    # Upload group: the directory below the asset upload directory that the
    # file is stored in.
    group: str
    # Builds the stored file name from the asset id, the detail row and the
    # file extension of the detected image format.
    filename_factory: Callable[[int, Any, str], str]

    def allowed_formats(self) -> list[str]:
        """Return the image formats that the configuration allows right now."""
        return getattr(fast_domain_config.assets, self.allowed_formats_setting)

    def max_size(self) -> int:
        """Return the upload size limit in bytes that the configuration sets right now."""
        return getattr(fast_domain_config.assets, self.max_size_setting)


def _link_screenshot_filename(item_id: int, _link: Any, ext: str) -> str:
    return f"link_screenshot_{item_id}_{uuid4().hex}{ext}"


def _youtube_thumbnail_filename(_item_id: int, youtube: Any, ext: str) -> str:
    return f"yt_thumb_{youtube.video_id}_{uuid4().hex}{ext}"


LINK_SCREENSHOT = ImageSubresourceSpec(
    expected_type=AssetType.LINK,
    detail_attr="link",
    not_found_detail="Link asset not found",
    media_not_found_detail="Screenshot not found",
    storage_path_attr="screenshot_storage_path",
    status_attr="screenshot_sync_status",
    synced_at_attr="screenshot_synced_at",
    manual_status_value=ScreenshotSyncStatus.MANUAL,
    none_status_value=ScreenshotSyncStatus.NONE,
    allowed_formats_setting="screenshot_allowed_formats",
    max_size_setting="screenshot_max_size_bytes",
    group="link",
    filename_factory=_link_screenshot_filename,
)

YOUTUBE_THUMBNAIL = ImageSubresourceSpec(
    expected_type=AssetType.YOUTUBE,
    detail_attr="youtube",
    not_found_detail="YouTube asset not found",
    media_not_found_detail="Thumbnail not found",
    storage_path_attr="thumbnail_storage_path",
    status_attr="thumbnail_sync_status",
    synced_at_attr="thumbnail_synced_at",
    manual_status_value=ThumbnailSyncStatus.MANUAL,
    none_status_value=ThumbnailSyncStatus.NONE,
    allowed_formats_setting="thumbnail_allowed_formats",
    max_size_setting="thumbnail_max_size_bytes",
    group="youtube",
    filename_factory=_youtube_thumbnail_filename,
)


class AssetImageSubresourceService:
    """Upload/delete transactions for asset image subresources (thumbnails, screenshots)."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.asset_item_service = AssetItemService(session=session)

    async def _get_typed_asset(self, *, item_id: int, spec: ImageSubresourceSpec):
        asset = await self.asset_item_service.get_asset_by_id(
            item_id,
            options=AssetItemRepository.type_detail_load_options(spec.expected_type),
        )
        detail = getattr(asset, spec.detail_attr, None) if asset is not None else None
        if asset is None or asset.type != spec.expected_type or detail is None:
            raise ResourceNotFoundError(spec.not_found_detail)
        return asset, detail

    async def upload_image_subresource(
        self,
        *,
        item_id: int,
        file: UploadFile,
        spec: ImageSubresourceSpec,
    ) -> dict:
        # The limits of this upload are the settings as they are when it starts.
        allowed_formats = spec.allowed_formats()
        max_size = spec.max_size()
        asset, detail = await self._get_typed_asset(item_id=item_id, spec=spec)
        staged = None
        file_info = None
        try:
            staged = await file_upload_service.stage_upload(
                file,
                upload_kind="asset",
                group=spec.group,
                max_size=max_size,
            )
            img_format, _ = await asyncio.to_thread(
                validate_image_path, staged.path, allowed_formats=allowed_formats
            )
            ext, _ = canonical_image_file_metadata(img_format)
            file_info = await file_upload_service.commit_staged_upload(
                staged,
                upload_kind="asset",
                group=spec.group,
                filename=spec.filename_factory(item_id, detail, ext),
            )
            existing_path = getattr(detail, spec.storage_path_attr)
            setattr(detail, spec.storage_path_attr, file_info["relative_path"])
            setattr(detail, spec.status_attr, spec.manual_status_value)
            setattr(detail, spec.synced_at_attr, datetime.now(timezone.utc))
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
        if existing_path and existing_path != file_info["relative_path"]:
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
        spec: ImageSubresourceSpec,
    ) -> dict:
        asset, detail = await self._get_typed_asset(item_id=item_id, spec=spec)
        existing_path = getattr(detail, spec.storage_path_attr)
        if existing_path:
            try:
                file_upload_service.delete_file(existing_path)
            except Exception:
                pass
        setattr(detail, spec.storage_path_attr, None)
        setattr(detail, spec.status_attr, spec.none_status_value)
        setattr(detail, spec.synced_at_attr, None)
        await self.session.commit()
        asset = await self.asset_item_service.get_asset_by_id(
            item_id, options=AssetItemRepository.detail_load_options()
        )
        return serialize_asset_item(asset)
