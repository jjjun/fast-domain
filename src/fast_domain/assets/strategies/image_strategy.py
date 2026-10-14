import asyncio
import logging
from typing import Any, Dict, Optional

from fast_domain.assets.models.asset_item import (
    AssetType,
    AssetVerificationStatus,
    AssetVisibility,
)
from fast_domain.assets.models.asset_item_image import AssetItemImageModel
from fast_domain.assets.strategies.base import AssetTypeStrategy
from fast_domain.config import config as fast_domain_config
from fast_domain.exceptions import ValidationError

logger = logging.getLogger(__name__)


class ImageStrategy(AssetTypeStrategy):
    """Image type specific logic."""

    async def create_asset(
        self,
        service: Any,
        title: Optional[str] = None,
        note: str = "",
        metadata: Optional[Dict[str, Any]] = None,
        **type_specific_params,
    ):
        return await service.create_file_backed_asset(
            strategy=self,
            asset_type=AssetType.IMAGE,
            asset_label="Image",
            verification_status=AssetVerificationStatus.NOT_REQUIRED,
            file=type_specific_params.get("file"),
            group=type_specific_params.get("group"),
            title=title,
            note=note,
            metadata=metadata,
            type_data={
                "width": type_specific_params.get("width", 0),
                "height": type_specific_params.get("height", 0),
            },
            visibility=type_specific_params.get("visibility", AssetVisibility.AUTHENTICATED),
            source=type_specific_params.get("source", ""),
        )

    def validate_create(self, data: Dict[str, Any]) -> None:
        title = data.get("title", "").strip()
        if not title:
            raise ValueError("title is required")

        for field in ["width", "height"]:
            if field in data and data[field] < 0:
                raise ValueError(f"{field} must be non-negative")

    async def prepare_file_backed_create_data(
        self,
        *,
        title: str,
        file: Any,
        type_data: Dict[str, Any],
    ) -> Dict[str, Any]:
        # services/__init__ imports asset_create_service, which imports strategy classes.
        from fast_domain.assets.services.image_validation import validate_image_path

        prepared = await super().prepare_file_backed_create_data(
            title=title,
            file=file,
            type_data=type_data,
        )
        width = prepared.get("width", 0)
        height = prepared.get("height", 0)
        try:
            _, (detected_width, detected_height) = await asyncio.to_thread(
                validate_image_path,
                file.path,
                allowed_formats=fast_domain_config.assets.image_allowed_formats,
            )
        except Exception as exc:
            logger.exception(
                "Failed to validate uploaded image",
                exc_info=(type(exc), exc, exc.__traceback__),
            )
            raise ValidationError("Failed to validate image") from exc
        prepared["width"] = detected_width if width == 0 else width
        prepared["height"] = detected_height if height == 0 else height
        return prepared

    def build_detail_model(self, data: Dict[str, Any]) -> Any:
        return AssetItemImageModel(
            width=data.get("width", 0),
            height=data.get("height", 0),
        )
