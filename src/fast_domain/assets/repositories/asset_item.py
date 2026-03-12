from datetime import datetime
from typing import List, Optional
import logging
from pathlib import Path

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from repom import AsyncBaseRepository, BaseRepository, FilterParams

logger = logging.getLogger(__name__)


class AssetItemFilterParams(FilterParams):
    title: Optional[str] = None
    type: Optional[str] = None


class AssetItemRepository(AsyncBaseRepository[AssetItemModel]):

    # デフォルト設定（明示的に指定）
    default_order_by = 'id:asc'

    def _build_filters(self, params: Optional[AssetItemFilterParams]) -> list:
        filters = []
        if params is None:
            return filters

        if params.title is not None:
            filters.append(self.model.title.contains(params.title))
        if params.type is not None:
            filters.append(self.model.type == params.type)
        return filters

    async def get_by_title(self, title: str) -> Optional[AssetItemModel]:
        """Return the first asset item matching the provided title."""

        if title is None:
            return None

        return await self.get_by("title", title, single=True)

    async def get_by_identity(
        self,
        identity_type: str,
        identity_key: str,
        *,
        include_deleted: bool = False,
    ) -> Optional[AssetItemModel]:
        if not identity_type or not identity_key:
            return None

        matches = await self.find(
            filters=[
                self.model.identity_type == identity_type,
                self.model.identity_key == identity_key,
            ],
            include_deleted=include_deleted,
            limit=1,
        )
        return matches[0] if matches else None

    async def list_purge_candidate_ids(
        self,
        *,
        deleted_before: datetime,
        limit: Optional[int] = None,
    ) -> list[int]:
        matches = await self.find(
            filters=[
                self.model.deleted_at.is_not(None),
                self.model.deleted_at <= deleted_before,
            ],
            include_deleted=True,
            order_by="deleted_at:asc,id:asc",
            limit=limit,
        )
        return [asset.id for asset in matches]


class SyncAssetItemRepository(BaseRepository[AssetItemModel]):

    default_order_by = "id:asc"

    def list_purge_candidate_ids(
        self,
        *,
        deleted_before: datetime,
        limit: Optional[int] = None,
    ) -> list[int]:
        query = self.session.query(self.model).filter(
            self.model.deleted_at.is_not(None),
            self.model.deleted_at <= deleted_before,
        ).order_by(self.model.deleted_at.asc(), self.model.id.asc())
        if limit is not None:
            query = query.limit(limit)
        return [asset.id for asset in query.all()]

    def permanent_delete_with_file(self, asset_id: int) -> bool:
        """物理ファイルと DB レコードを完全削除

        バッチ処理から呼び出されることを想定。
        削除済み（deleted_at が設定されている）アセットを対象とします。

        Args:
            asset_id: 削除するアセットのID

        Returns:
            bool: 削除成功したか
        """
        # 削除済みレコードも含めて取得
        asset = self.get_by_id(asset_id, include_deleted=True)
        if not asset:
            logger.warning(f"Asset {asset_id} not found")
            return False

        # 物理ファイル削除（ファイルを持つタイプのみ）
        if asset.type in [AssetType.VIDEO, AssetType.AUDIO,
                          AssetType.VOICE, AssetType.IMAGE]:
            file_path = Path(asset.storage_path)
            if file_path.exists():
                try:
                    file_path.unlink()
                    logger.info(f"Deleted file: {file_path}")
                except Exception as e:
                    logger.error(f"Failed to delete file: {file_path}, {e}")
                    return False
            else:
                logger.warning(f"File not found: {file_path}")

        # DB削除（CASCADE で中間テーブルも自動削除）
        if self.permanent_delete(asset_id):
            logger.info(f"Permanently deleted asset {asset_id}")
            return True
        else:
            logger.error(f"Failed to permanently delete asset {asset_id}")
            return False


