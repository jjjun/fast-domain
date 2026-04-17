"""Audio asset type strategy."""

from typing import Any, Dict, Optional

from fastapi import UploadFile

from fast_domain.assets.models.asset_item import (
    AssetType,
    AssetVerificationStatus,
    AssetVisibility,
)
from fast_domain.assets.models.asset_item_audio import AssetItemAudioModel
from fast_domain.assets.strategies.base import AssetTypeStrategy


class AudioStrategy(AssetTypeStrategy):
    """Audio type specific logic."""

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
            asset_type=AssetType.AUDIO,
            asset_label="Audio",
            verification_status=AssetVerificationStatus.PENDING,
            file=type_specific_params.get("file"),
            group=type_specific_params.get("group"),
            title=title,
            note=note,
            metadata=metadata,
            type_data={
                "duration_ms": type_specific_params.get("duration_ms", 0),
            },
            visibility=type_specific_params.get("visibility", AssetVisibility.AUTHENTICATED),
            source=type_specific_params.get("source", ""),
        )

    def validate_create(self, data: Dict[str, Any]) -> None:
        title = data.get("title", "").strip()
        if not title:
            raise ValueError("title is required")

        duration_ms = data.get("duration_ms", 0)
        if duration_ms < 0:
            raise ValueError("duration_ms must be non-negative")

    def build_detail_model(self, data: Dict[str, Any]) -> Any:
        return AssetItemAudioModel(duration_ms=data.get("duration_ms", 0))
