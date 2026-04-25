from datetime import datetime
from typing import Optional

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from repom import AsyncBaseRepository, BaseRepository, FilterParams
from sqlalchemy import func, or_, select


class AssetItemFilterParams(FilterParams):
    q: Optional[str] = None
    type: Optional[AssetType] = None
    source: Optional[str] = None


class AssetItemRepository(AsyncBaseRepository[AssetItemModel]):
    allowed_order_columns = AsyncBaseRepository.allowed_order_columns + ["deleted_at"]
    default_order_by = "id:asc"

    def _build_filters(self, params: Optional[AssetItemFilterParams]) -> list:
        filters = []
        if params is None:
            return filters

        if params.q is not None:
            filters.append(
                or_(
                    self.model.title.contains(params.q),
                    self.model.note.contains(params.q),
                )
            )
        if params.type is not None:
            filters.append(self.model.type == params.type)
        if params.source is not None:
            filters.append(self.model.source == params.source)
        return filters

    async def get_by_title(self, title: str) -> Optional[AssetItemModel]:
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
        stmt = (
            select(AssetItemModel.id)
            .where(
                AssetItemModel.deleted_at.is_not(None),
                AssetItemModel.deleted_at <= deleted_before,
            )
            .order_by(AssetItemModel.deleted_at.asc())
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_source_counts(self) -> list[tuple[str, int]]:
        """Return active asset counts grouped by registration source."""
        stmt = (
            select(AssetItemModel.source, func.count(AssetItemModel.id))
            .where(AssetItemModel.deleted_at.is_(None))
            .group_by(AssetItemModel.source)
            .order_by(AssetItemModel.source.asc())
        )
        result = await self.session.execute(stmt)
        return [(source, count) for source, count in result.all()]


class SyncAssetItemRepository(BaseRepository[AssetItemModel]):
    allowed_order_columns = BaseRepository.allowed_order_columns + ["deleted_at"]
    default_order_by = "id:asc"

    def get_by_identity(
        self,
        identity_type: str,
        identity_key: str,
        *,
        include_deleted: bool = False,
    ) -> Optional[AssetItemModel]:
        if not identity_type or not identity_key:
            return None

        query = self.session.query(self.model).filter(
            self.model.identity_type == identity_type,
            self.model.identity_key == identity_key,
        )
        if not include_deleted and hasattr(self.model, "deleted_at"):
            query = query.filter(self.model.deleted_at.is_(None))
        return query.order_by(self.model.id.asc()).first()

    def list_purge_candidate_ids(
        self,
        *,
        deleted_before: datetime,
        limit: Optional[int] = None,
    ) -> list[int]:
        stmt = (
            select(AssetItemModel.id)
            .where(
                AssetItemModel.deleted_at.is_not(None),
                AssetItemModel.deleted_at <= deleted_before,
            )
            .order_by(AssetItemModel.deleted_at.asc(), AssetItemModel.id.asc())
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        result = self.session.execute(stmt)
        return list(result.scalars().all())
