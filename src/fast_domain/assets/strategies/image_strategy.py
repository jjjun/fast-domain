from io import BytesIO
from typing import Any, Dict, Optional

from fastapi import UploadFile

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_image import AssetItemImageModel
from fast_domain.assets.services.asset_identity_service import AssetIdentityService
from fast_domain.assets.services.asset_title_service import AssetTitleService
from fast_domain.assets.strategies.base import AssetTypeStrategy
from fast_domain.exceptions import ValidationError


class ImageStrategy(AssetTypeStrategy):
    """Image type specific logic."""

    async def create_asset(
        self,
        service: Any,
        title: Optional[str] = None,
        note: str = "",
        metadata: Optional[Dict[str, Any]] = None,
        **type_specific_params,
    ) -> AssetItemModel:
        from fast_domain.files import file_upload_service

        file: UploadFile = type_specific_params.get("file")
        width: int = type_specific_params.get("width", 0)
        height: int = type_specific_params.get("height", 0)

        if not file:
            raise ValidationError("file is required for image asset")

        title = AssetTitleService.resolve_upload_title(
            provided_title=title,
            file=file,
            asset_label="Image",
        )
        metadata = metadata or {}
        identity_type, identity_key = await AssetIdentityService.build_file_identity_from_upload(file)
        await AssetIdentityService.ensure_unique_identity(
            service.asset_repo,
            identity_type,
            identity_key,
        )

        if width == 0 or height == 0:
            try:
                from PIL import Image

                contents = await file.read()
                image = Image.open(BytesIO(contents))
                width, height = image.size
                await file.seek(0)
            except Exception as exc:
                raise ValidationError(f"Failed to detect image dimensions: {exc}") from exc

        self.validate_create(
            {
                "title": title,
                "width": width,
                "height": height,
            }
        )

        file_path = None

        try:
            file_info = await file_upload_service.upload_file(
                file=file,
                category="asset_image",
            )
            file_path = file_info["file_path"]

            image_model = AssetItemImageModel(
                width=width,
                height=height,
            )
            asset_item = AssetItemModel(
                title=title,
                type=AssetType.IMAGE,
                identity_type=identity_type,
                identity_key=identity_key,
                meta=metadata,
                storage_path=file_info["relative_path"],
                size_bytes=file_info["file_size"],
                note=note,
            )

            return await self._persist_asset_with_detail(
                service=service,
                asset_item=asset_item,
                detail_model=image_model,
            )
        except Exception as exc:
            await self._rollback_with_optional_cleanup(
                service=service,
                exc=exc,
                message="Failed to create image asset",
                cleanup=((lambda: file_upload_service.delete_file(file_path)) if file_path else None),
            )

    def validate_create(self, data: Dict[str, Any]) -> None:
        title = data.get("title", "").strip()
        if not title:
            raise ValueError("title is required")

        for field in ["width", "height"]:
            if field in data and data[field] < 0:
                raise ValueError(f"{field} must be non-negative")

    def validate_update(self, data: Dict[str, Any]) -> None:
        for field in ["width", "height"]:
            if field in data and data[field] is not None and data[field] < 0:
                raise ValueError(f"{field} must be non-negative")

    def apply_update(self, asset_item, update_data: Dict[str, Any]) -> None:
        if not asset_item.image:
            return

        if "width" in update_data and update_data["width"] is not None:
            asset_item.image.width = update_data["width"]
        if "height" in update_data and update_data["height"] is not None:
            asset_item.image.height = update_data["height"]
