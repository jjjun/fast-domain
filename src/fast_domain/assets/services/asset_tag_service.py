"""
Asset Tag Service

アセットとタグの関連付けを管理するサービス。
"""

from typing import Dict, Any, Optional
from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.assets.models.asset_item import AssetItemModel
from fast_domain.assets.repositories.asset_item import AssetItemRepository
from fast_domain.assets.repositories.asset_item_tag import AssetItemTagRepository
from fast_domain.assets.serializers import serialize_asset_item, serialize_asset_tag
from fast_domain.exceptions import (
    ResourceNotFoundError,
    ValidationError,
    ServiceError,
)


class AssetTagService:
    """
    アセットのタグ管理を担当するサービス

    責務:
    - アセットへのタグ追加
    - アセットからのタグ削除
    - アセットのタグ一括設定
    """

    def __init__(
        self,
        asset_repo: Optional[AssetItemRepository] = None,
        tag_repo: Optional[AssetItemTagRepository] = None,
        session: Optional[AsyncSession] = None,
    ):
        """
        AssetTagService の初期化

        Args:
            asset_repo: AssetItem リポジトリ（省略時は新規作成）
            tag_repo: AssetItemTag リポジトリ（省略時は新規作成）
            session: データベースセッション（省略時はNone）
        """
        self.session = session
        self.asset_repo = asset_repo or AssetItemRepository(AssetItemModel, session=session)
        self.tag_repo = tag_repo or AssetItemTagRepository(session=session)

    async def get_tag_detail(self, tag_id: int) -> Dict[str, Any]:
        tag = await self.tag_repo.get_by_id(tag_id)
        if not tag:
            raise ResourceNotFoundError(f"Tag with id {tag_id} not found")
        return serialize_asset_tag(tag)

    async def update_tag(
        self,
        tag_id: int,
        *,
        name: Optional[str] = None,
    ) -> Dict[str, Any]:
        try:
            tag = await self.tag_repo.get_by_id(tag_id)
            if not tag:
                raise ResourceNotFoundError(f"Tag with id {tag_id} not found")

            if name is not None and name != tag.name:
                existing_tag = await self.tag_repo.get_by_name(name)
                if existing_tag and existing_tag.id != tag_id:
                    raise ValidationError("Tag with this name already exists")
                tag.name = name

            await self.tag_repo.save(tag)
            return serialize_asset_tag(tag)
        except (ResourceNotFoundError, ValidationError):
            await self.session.rollback()
            raise
        except Exception as e:
            await self.session.rollback()
            raise ServiceError(f"Failed to update tag {tag_id}: {str(e)}") from e

    async def delete_tag(self, tag_id: int) -> Dict[str, Any]:
        try:
            tag = await self.tag_repo.get_by_id(tag_id)
            if not tag:
                raise ResourceNotFoundError(f"Tag with id {tag_id} not found")

            tag_dict = serialize_asset_tag(tag)
            await self.tag_repo.remove(tag)
            return tag_dict
        except ResourceNotFoundError:
            await self.session.rollback()
            raise
        except Exception as e:
            await self.session.rollback()
            raise ServiceError(f"Failed to delete tag {tag_id}: {str(e)}") from e

    async def add_tags(
        self,
        asset_id: int,
        tag_names: list[str],
    ) -> Dict[str, Any]:
        """
        アセットにタグを追加

        タグが存在しない場合は自動的に作成します。
        既に関連付けられているタグは無視します。

        Args:
            asset_id: アセット ID
            tag_names: タグ名のリスト

        Returns:
            {
                "added_count": 追加されたタグの数,
                "added_tags": 追加されたタグのリスト,
                "asset": アセット情報（タグ含む）
            }

        Raises:
            ResourceNotFoundError: アセットが見つからない場合
            ValidationError: タグ名が不正な場合
            ServiceError: その他のエラー
        """
        try:
            # アセット取得
            asset = await self.asset_repo.get_by_id(asset_id)
            if not asset:
                raise ResourceNotFoundError(f"Asset with id {asset_id} not found")

            # バリデーション
            if not tag_names:
                raise ValidationError("tag_names is required and must not be empty")

            added_tags = []
            existing_tag_names = {tag.name for tag in asset.tags}

            for tag_name in tag_names:
                # 空文字チェック
                if not tag_name or not tag_name.strip():
                    raise ValidationError(f"Tag name cannot be empty")

                tag_name = tag_name.strip()

                # 既に関連付けられている場合はスキップ
                if tag_name in existing_tag_names:
                    continue

                # タグを取得または作成
                tag = await self.tag_repo.get_or_create(tag_name)

                # アセットにタグを追加
                asset.tags.append(tag)
                added_tags.append(serialize_asset_tag(tag))

            await self.session.commit()

            return {
                "added_count": len(added_tags),
                "added_tags": added_tags,
                "asset": serialize_asset_item(asset),
            }

        except (ResourceNotFoundError, ValidationError):
            await self.session.rollback()
            raise
        except Exception as e:
            await self.session.rollback()
            raise ServiceError(f"Failed to add tags to asset {asset_id}: {str(e)}") from e

    async def remove_tag(
        self,
        asset_id: int,
        tag_id: int,
    ) -> Dict[str, Any]:
        """
        アセットからタグを削除

        Args:
            asset_id: アセット ID
            tag_id: タグ ID

        Returns:
            {
                "asset": アセット情報（タグ含む）
            }

        Raises:
            ResourceNotFoundError: アセットまたはタグが見つからない、または関連付けられていない場合
            ServiceError: その他のエラー
        """
        try:
            # アセット取得
            asset = await self.asset_repo.get_by_id(asset_id)
            if not asset:
                raise ResourceNotFoundError(f"Asset with id {asset_id} not found")

            # タグ取得
            tag = await self.tag_repo.get_by_id(tag_id)
            if not tag:
                raise ResourceNotFoundError(f"Tag with id {tag_id} not found")

            # アセットにタグが関連付けられているか確認
            if tag not in asset.tags:
                raise ResourceNotFoundError(
                    f"Tag {tag_id} is not associated with asset {asset_id}"
                )

            # タグを削除
            asset.tags.remove(tag)
            await self.session.commit()

            return {
                "asset": serialize_asset_item(asset),
            }

        except ResourceNotFoundError:
            await self.session.rollback()
            raise
        except Exception as e:
            await self.session.rollback()
            raise ServiceError(
                f"Failed to remove tag {tag_id} from asset {asset_id}: {str(e)}"
            ) from e

    async def set_tags(
        self,
        asset_id: int,
        tag_names: list[str],
    ) -> Dict[str, Any]:
        """
        アセットのタグを完全に置き換え

        既存のタグをすべて削除し、指定されたタグを設定します。
        AI による自動タグ付けなどに便利です。

        Args:
            asset_id: アセット ID
            tag_names: タグ名のリスト

        Returns:
            {
                "removed_count": 削除されたタグの数,
                "added_count": 追加されたタグの数,
                "tags": 設定されたタグのリスト,
                "asset": アセット情報（タグ含む）
            }

        Raises:
            ResourceNotFoundError: アセットが見つからない場合
            ValidationError: タグ名が不正な場合
            ServiceError: その他のエラー
        """
        try:
            # アセット取得
            asset = await self.asset_repo.get_by_id(asset_id)
            if not asset:
                raise ResourceNotFoundError(f"Asset with id {asset_id} not found")

            # バリデーション
            if tag_names is None:
                raise ValidationError("tag_names is required (use empty list to clear all tags)")

            # 既存のタグをカウント
            removed_count = len(asset.tags)

            # 既存のタグをすべて削除
            asset.tags.clear()

            # 新しいタグを追加
            added_tags = []
            unique_tag_names = set()

            for tag_name in tag_names:
                # 空文字チェック
                if not tag_name or not tag_name.strip():
                    raise ValidationError(f"Tag name cannot be empty")

                tag_name = tag_name.strip()

                # 重複チェック（同じリスト内での重複を防ぐ）
                if tag_name in unique_tag_names:
                    continue
                unique_tag_names.add(tag_name)

                # タグを取得または作成
                tag = await self.tag_repo.get_or_create(tag_name)

                # アセットにタグを追加
                asset.tags.append(tag)
                added_tags.append(serialize_asset_tag(tag))

            await self.session.commit()

            return {
                "removed_count": removed_count,
                "added_count": len(added_tags),
                "tags": added_tags,
                "asset": serialize_asset_item(asset),
            }

        except (ResourceNotFoundError, ValidationError):
            await self.session.rollback()
            raise
        except Exception as e:
            await self.session.rollback()
            raise ServiceError(f"Failed to set tags for asset {asset_id}: {str(e)}") from e
