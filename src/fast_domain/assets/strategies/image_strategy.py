from io import BytesIO
from typing import Dict, Any, Optional

from fastapi import UploadFile

from fast_domain.assets.models.asset_item import AssetType, AssetItemModel
from fast_domain.assets.models.asset_item_image import AssetItemImageModel
from fast_domain.assets.services.asset_identity_service import AssetIdentityService
from fast_domain.assets.services.asset_title_service import AssetTitleService
from fast_domain.assets.strategies.base import AssetTypeStrategy
from fast_domain.exceptions import ValidationError, DuplicateResourceError, ServiceError


class ImageStrategy(AssetTypeStrategy):
    """Image type specific logic"""

    async def create_asset(
        self,
        service: Any,
        title: Optional[str] = None,
        note: str = "",
        metadata: Optional[Dict[str, Any]] = None,
        **type_specific_params
    ) -> AssetItemModel:
        """Image アセット作成"""
        from fast_domain.files import file_upload_service

        # パラメータ取得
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

        # 画像サイズが0の場合、ファイルから自動検出
        if width == 0 or height == 0:
            try:
                from PIL import Image

                # ファイルの先頭部分を読み込んで画像サイズを取得
                contents = await file.read()
                image = Image.open(BytesIO(contents))
                width, height = image.size
                # ファイルポインタを先頭に戻す
                await file.seek(0)
            except Exception as e:
                raise ValidationError(f"Failed to detect image dimensions: {str(e)}") from e

        # バリデーション
        self.validate_create({
            "title": title,
            "width": width,
            "height": height,
        })

        file_path = None

        try:
            # ファイルアップロード
            file_info = await file_upload_service.upload_file(
                file=file,
                category="asset_image",
            )
            file_path = file_info["file_path"]

            # AssetItemImage 作成
            image_model = AssetItemImageModel(
                width=width,
                height=height,
            )

            # AssetItem 作成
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

            service.session.add(asset_item)
            await service.session.flush()

            image_model.asset_item_id = asset_item.id
            service.session.add(image_model)
            await service.session.commit()

            await service.session.refresh(asset_item)
            await service.session.refresh(image_model)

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
            raise ServiceError(f"Failed to create image asset: {str(e)}") from e

    def validate_create(self, data: Dict[str, Any]) -> None:
        """Image 作成時のバリデーション"""
        title = data.get("title", "").strip()
        if not title:
            raise ValueError("title is required")

        for field in ['width', 'height']:
            if field in data and data[field] < 0:
                raise ValueError(f"{field} must be non-negative")

    def validate_update(self, data: Dict[str, Any]) -> None:
        """Image 更新時のバリデーション"""
        for field in ['width', 'height']:
            if field in data and data[field] is not None and data[field] < 0:
                raise ValueError(f"{field} must be non-negative")

    def apply_update(self, asset_item, update_data: Dict[str, Any]) -> None:
        """Image 固有フィールドの更新を適用"""
        if not asset_item.image:
            return

        if 'width' in update_data and update_data['width'] is not None:
            asset_item.image.width = update_data['width']
        if 'height' in update_data and update_data['height'] is not None:
            asset_item.image.height = update_data['height']
