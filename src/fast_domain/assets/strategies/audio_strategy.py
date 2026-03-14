"""Audio asset type strategy"""
from typing import Dict, Any, Optional

from fastapi import UploadFile

from fast_domain.assets.models.asset_item import AssetType, AssetItemModel
from fast_domain.assets.models.asset_item_audio import AssetItemAudioModel
from fast_domain.assets.services.asset_identity_service import AssetIdentityService
from fast_domain.assets.services.asset_title_service import AssetTitleService
from fast_domain.assets.strategies.base import AssetTypeStrategy
from fast_domain.exceptions import ValidationError, DuplicateResourceError, ServiceError


class AudioStrategy(AssetTypeStrategy):
    """Audio type specific logic"""

    async def create_asset(
        self,
        service: Any,
        title: Optional[str] = None,
        note: str = "",
        metadata: Optional[Dict[str, Any]] = None,
        **type_specific_params
    ) -> AssetItemModel:
        """Audio アセット作成"""
        from fast_domain.files import file_upload_service

        # パラメータ取得
        file: UploadFile = type_specific_params.get("file")
        duration_ms: int = type_specific_params.get("duration_ms", 0)

        if not file:
            raise ValidationError("file is required for audio asset")

        title = AssetTitleService.resolve_upload_title(
            provided_title=title,
            file=file,
            asset_label="Audio",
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
            "duration_ms": duration_ms,
        })

        file_path = None

        try:
            # ファイルアップロード
            file_info = await file_upload_service.upload_file(
                file=file,
                category="asset_audio",
            )
            file_path = file_info["file_path"]

            # AssetItemAudio 作成
            audio_model = AssetItemAudioModel(
                duration_ms=duration_ms,
            )

            # AssetItem 作成
            asset_item = AssetItemModel(
                title=title,
                type=AssetType.AUDIO,
                identity_type=identity_type,
                identity_key=identity_key,
                meta=metadata,
                storage_path=file_info["relative_path"],
                size_bytes=file_info["file_size"],
                note=note,
            )

            service.session.add(asset_item)
            await service.session.flush()

            audio_model.asset_item_id = asset_item.id
            service.session.add(audio_model)
            await service.session.commit()

            await service.session.refresh(asset_item)
            await service.session.refresh(audio_model)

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
            raise ServiceError(f"Failed to create audio asset: {str(e)}") from e

    def validate_create(self, data: Dict[str, Any]) -> None:
        """Audio 作成時のバリデーション"""
        title = data.get("title", "").strip()
        if not title:
            raise ValueError("title is required")

        duration_ms = data.get("duration_ms", 0)
        if duration_ms < 0:
            raise ValueError("duration_ms must be non-negative")

    def validate_update(self, data: Dict[str, Any]) -> None:
        """Audio 更新時のバリデーション"""
        if 'duration_ms' in data and data['duration_ms'] is not None and data['duration_ms'] < 0:
            raise ValueError("duration_ms must be non-negative")

    def apply_update(self, asset_item, update_data: Dict[str, Any]) -> None:
        """Audio 固有フィールドの更新を適用"""
        if not asset_item.audio:
            return

        if 'duration_ms' in update_data and update_data['duration_ms'] is not None:
            asset_item.audio.duration_ms = update_data['duration_ms']
