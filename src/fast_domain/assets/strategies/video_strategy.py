"""Video asset type strategy."""

from typing import Any, Dict, Optional

from fastapi import UploadFile

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_video import AssetItemVideoModel
from fast_domain.assets.services.asset_identity_service import AssetIdentityService
from fast_domain.assets.services.asset_title_service import AssetTitleService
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
    ) -> AssetItemModel:
        from fast_domain.files import file_upload_service

        file: UploadFile = type_specific_params.get("file")
        width: int = type_specific_params.get("width", 0)
        height: int = type_specific_params.get("height", 0)
        fps: int = type_specific_params.get("fps", 0)
        duration_ms: int = type_specific_params.get("duration_ms", 0)
        codec: str = type_specific_params.get("codec", "")

        if not file:
            raise ValidationError("file is required for video asset")

        title = AssetTitleService.resolve_upload_title(
            provided_title=title,
            file=file,
            asset_label="Video",
        )
        metadata = metadata or {}
        identity_type, identity_key = await AssetIdentityService.build_file_identity_from_upload(file)
        await AssetIdentityService.ensure_unique_identity(
            service.asset_repo,
            identity_type,
            identity_key,
        )

        self.validate_create(
            {
                "title": title,
                "width": width,
                "height": height,
                "fps": fps,
                "duration_ms": duration_ms,
            }
        )

        file_path = None

        try:
            file_info = await file_upload_service.upload_file(
                file=file,
                category="asset_video",
            )
            file_path = file_info["file_path"]

            if file_info["file_extension"].lower() != ".mp4":
                raise ValidationError("Only mp4 video files are supported")

            video_model = AssetItemVideoModel(
                width=width,
                height=height,
                fps=fps,
                duration_ms=duration_ms,
                codec=codec or "mp4",
            )
            asset_item = AssetItemModel(
                title=title,
                type=AssetType.VIDEO,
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
                detail_model=video_model,
            )
        except Exception as exc:
            await self._rollback_with_optional_cleanup(
                service=service,
                exc=exc,
                message="Failed to create video asset",
                cleanup=((lambda: file_upload_service.delete_file(file_path)) if file_path else None),
            )

    def validate_create(self, data: Dict[str, Any]) -> None:
        title = data.get("title", "").strip()
        if not title:
            raise ValueError("title is required")

        for field in ["width", "height", "fps", "duration_ms"]:
            if field in data and data[field] < 0:
                raise ValueError(f"{field} must be non-negative")

    def validate_update(self, data: Dict[str, Any]) -> None:
        for field in ["width", "height", "fps", "duration_ms"]:
            if field in data and data[field] is not None and data[field] < 0:
                raise ValueError(f"{field} must be non-negative")

    def apply_update(self, asset_item, update_data: Dict[str, Any]) -> None:
        if not asset_item.video:
            return

        field_mapping = {
            "width": "width",
            "height": "height",
            "fps": "fps",
            "duration_ms": "duration_ms",
            "codec": "codec",
        }

        for field, attr in field_mapping.items():
            if field in update_data and update_data[field] is not None:
                setattr(asset_item.video, attr, update_data[field])
