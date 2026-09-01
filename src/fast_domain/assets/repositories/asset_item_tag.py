from typing import Optional

from repom import AsyncBaseRepository
from sqlalchemy import select

from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
from fast_domain.assets.tag_names import normalize_asset_tag_name
from fast_domain.repom import FilterParams


class AssetItemTagFilterParams(FilterParams):
    name: Optional[str] = None


class AssetItemTagRepository(AsyncBaseRepository[AssetItemTagModel]):
    # Extend allowed order columns to include 'name'
    allowed_order_columns = AsyncBaseRepository.allowed_order_columns + ["name"]
    default_order_by = "name:asc"

    def _build_filters(self, params: Optional[AssetItemTagFilterParams]) -> list:
        filters = []
        if params is None:
            return filters

        if params.name is not None:
            filters.append(self.model.name.contains(params.name))
        return filters

    async def get_by_name(self, name: str) -> Optional[AssetItemTagModel]:
        """指定された名前のタグを取得"""
        if name is None:
            return None
        return await self.get_by("name", normalize_asset_tag_name(name), single=True)

    async def get_by_ids(self, tag_ids: list[int]) -> list[AssetItemTagModel]:
        """Load tags for a bulk operation in one query."""
        if not tag_ids:
            return []

        result = await self.session.execute(
            select(self.model).where(self.model.id.in_(tag_ids))
        )
        return list(result.scalars().all())

    async def get_by_names(self, names: list[str]) -> list[AssetItemTagModel]:
        """Load normalized tag names for a bulk operation in one query."""
        if not names:
            return []

        result = await self.session.execute(
            select(self.model).where(self.model.name.in_(names))
        )
        return list(result.scalars().all())

    async def create_many(self, names: list[str]) -> list[AssetItemTagModel]:
        """Create tags together so callers can flush once."""
        if not names:
            return []

        tags = [self.model(name=name) for name in names]
        self.session.add_all(tags)
        await self.session.flush()
        return tags

    async def get_or_create(self, name: str) -> AssetItemTagModel:
        """
        タグを取得または作成

        既存のタグがあればそれを返し、なければ新規作成します。
        コミットは呼び出し側で行う必要があります。

        Args:
            name: タグ名

        Returns:
            AssetItemTagModel: タグインスタンス
        """
        normalized_name = normalize_asset_tag_name(name)
        tag = await self.get_by_name(normalized_name)
        if not tag:
            tag = self.model(name=normalized_name)
            self.session.add(tag)
            await self.session.flush()
        return tag
