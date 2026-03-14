"""Video asset type strategy"""
from typing import Dict, Any, Optional

from fastapi import UploadFile

from fast_domain.assets.models.asset_item import AssetType, AssetItemModel
from fast_domain.assets.models.asset_item_video import AssetItemVideoModel
from fast_domain.assets.services.asset_identity_service import AssetIdentityService
from fast_domain.assets.services.asset_title_service import AssetTitleService
from fast_domain.assets.strategies.base import AssetTypeStrategy
from fast_domain.exceptions import ValidationError, DuplicateResourceError, ServiceError


class VideoStrategy(AssetTypeStrategy):
    """Video type specific logic"""

    async def create_asset(
        self,
        service: Any,
        title: Optional[str] = None,
        note: str = "",
        metadata: Optional[Dict[str, Any]] = None,
        **type_specific_params
    ) -> AssetItemModel:
        """Video アセット作成"""
        from fast_domain.files import file_upload_service

        # パラメータ取得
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

        # バリデーション
        self.validate_create({
            "title": title,
            "width": width,
            "height": height,
            "fps": fps,
            "duration_ms": duration_ms,
        })

        file_path = None

        try:
            # ファイルアップロード
            file_info = await file_upload_service.upload_file(
                file=file,
                category="asset_video",
            )
            file_path = file_info["file_path"]

            # MP4形式チェック
            if file_info["file_extension"].lower() != ".mp4":
                raise ValidationError("Only mp4 video files are supported")

            # AssetItemVideo 作成
            video_model = AssetItemVideoModel(
                width=width,
                height=height,
                fps=fps,
                duration_ms=duration_ms,
                codec=codec or "mp4",
            )

            # AssetItem 作成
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

            service.session.add(asset_item)
            await service.session.flush()

            video_model.asset_item_id = asset_item.id
            service.session.add(video_model)
            await service.session.commit()

            await service.session.refresh(asset_item)
            await service.session.refresh(video_model)

            return asset_item

        except Exception as e:
            await service.session.rollback()
            # ファイル削除
            if file_path:
                try:
                    file_upload_service.delete_file(file_path)
                except Exception:
                    pass

            if isinstance(e, (ValidationError, DuplicateResourceError)):
                raise
            raise ServiceError(f"Failed to create video asset: {str(e)}") from e

    def validate_create(self, data: Dict[str, Any]) -> None:
        """Video 作成時のバリデーション"""
        title = data.get("title", "").strip()
        if not title:
            raise ValueError("title is required")

        # 寸法とFPSは非負であるべき
        for field in ['width', 'height', 'fps', 'duration_ms']:
            if field in data and data[field] < 0:
                raise ValueError(f"{field} must be non-negative")

    def validate_update(self, data: Dict[str, Any]) -> None:
        """Video 更新時のバリデーション"""
        for field in ['width', 'height', 'fps', 'duration_ms']:
            if field in data and data[field] is not None and data[field] < 0:
                raise ValueError(f"{field} must be non-negative")

    def apply_update(self, asset_item, update_data: Dict[str, Any]) -> None:
        """Video 固有フィールドの更新を適用"""
        if not asset_item.video:
            return

        field_mapping = {
            'width': 'width',
            'height': 'height',
            'fps': 'fps',
            'duration_ms': 'duration_ms',
            'codec': 'codec',
        }

        for field, attr in field_mapping.items():
            if field in update_data and update_data[field] is not None:
                setattr(asset_item.video, attr, update_data[field])
