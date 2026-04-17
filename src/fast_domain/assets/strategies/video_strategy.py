"""Video asset type strategy."""

from typing import Any, Dict, Optional

from fast_domain.assets.models.asset_item import (
    AssetType,
    AssetVerificationStatus,
    AssetVisibility,
)
from fast_domain.assets.models.asset_item_video import AssetItemVideoModel
from fast_domain.assets.strategies.base import AssetTypeStrategy
from fast_domain.exceptions import ValidationError


class VideoStrategy(AssetTypeStrategy):
    """Video type specific logic."""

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
            asset_type=AssetType.VIDEO,
            asset_label="Video",
            verification_status=AssetVerificationStatus.PENDING,
            file=type_specific_params.get("file"),
            group=type_specific_params.get("group"),
            title=title,
            note=note,
            metadata=metadata,
            type_data={
                "width": type_specific_params.get("width", 0),
                "height": type_specific_params.get("height", 0),
                "fps": type_specific_params.get("fps", 0),
                "duration_ms": type_specific_params.get("duration_ms", 0),
                "codec": type_specific_params.get("codec", ""),
            },
            visibility=type_specific_params.get("visibility", AssetVisibility.AUTHENTICATED),
            source=type_specific_params.get("source", ""),
        )

    def validate_create(self, data: Dict[str, Any]) -> None:
        title = data.get("title", "").strip()
        if not title:
            raise ValueError("title is required")

        for field in ["width", "height", "fps", "duration_ms"]:
            if field in data and data[field] < 0:
                raise ValueError(f"{field} must be non-negative")

    def finalize_file_backed_create_data(
        self,
        data: Dict[str, Any],
        *,
        file_info: Dict[str, Any],
    ) -> Dict[str, Any]:
        if file_info["file_extension"].lower() != ".mp4":
            raise ValidationError("Only mp4 video files are supported")
        return data

    def build_detail_model(self, data: Dict[str, Any]) -> Any:
        return AssetItemVideoModel(
            width=data.get("width", 0),
            height=data.get("height", 0),
            fps=data.get("fps", 0),
            duration_ms=data.get("duration_ms", 0),
            codec=data.get("codec", "") or "mp4",
        )
