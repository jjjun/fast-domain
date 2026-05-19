from datetime import datetime
from typing import Callable, Optional

from repom import AsyncBaseRepository, BaseRepository, FilterParams
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import selectinload

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
from fast_domain.assets.tag_names import normalize_asset_tag_names


class AssetItemFilterParams(FilterParams):
    q: Optional[str] = None
    type: Optional[AssetType] = None
    source: Optional[str] = None
    tags: Optional[list[str]] = None


def _build_asset_item_filters(repo, params: Optional[AssetItemFilterParams]) -> list:
    filters = []
    if params is None:
        return filters

    if params.q is not None:
        filters.append(
            or_(
                repo.model.title.contains(params.q),
                repo.model.note.contains(params.q),
            )
        )
    if params.type is not None:
        filters.append(repo.model.type == params.type)
    if params.source is not None:
        filters.append(repo.model.source == params.source)
    if params.tags:
        normalized_tags = normalize_asset_tag_names(params.tags)
        filters.append(
            repo.model.tags.any(func.lower(AssetItemTagModel.name).in_(normalized_tags))
        )
    return filters


class AssetItemRepository(AsyncBaseRepository[AssetItemModel]):
    allowed_order_columns = AsyncBaseRepository.allowed_order_columns + ["deleted_at"]
    default_order_by = "id:asc"

    @staticmethod
    def detail_load_options(*, include_tags: bool = True) -> list:
        options = [
            selectinload(AssetItemModel.audio),
            selectinload(AssetItemModel.image),
            selectinload(AssetItemModel.video),
            selectinload(AssetItemModel.youtube),
            selectinload(AssetItemModel.link),
        ]
        if include_tags:
            options.append(selectinload(AssetItemModel.tags))
        return options

    @staticmethod
    def type_detail_load_options(
        asset_type: AssetType,
        *,
        include_tags: bool = False,
    ) -> list:
        type_options = {
            AssetType.AUDIO: selectinload(AssetItemModel.audio),
            AssetType.IMAGE: selectinload(AssetItemModel.image),
            AssetType.VIDEO: selectinload(AssetItemModel.video),
            AssetType.YOUTUBE: selectinload(AssetItemModel.youtube),
            AssetType.LINK: selectinload(AssetItemModel.link),
        }
        options = [type_options[asset_type]]
        if include_tags:
            options.append(selectinload(AssetItemModel.tags))
        return options

    @staticmethod
    def tag_load_options() -> list:
        return [selectinload(AssetItemModel.tags)]

    def _build_filters(self, params: Optional[AssetItemFilterParams]) -> list:
        return _build_asset_item_filters(self, params)

    async def find(
        self,
        params: Optional[FilterParams] = None,
        filters: Optional[list[Callable]] = None,
        include_deleted: bool = False,
        **kwargs,
    ) -> list[AssetItemModel]:
        query = select(self.model).execution_options(populate_existing=True)
        base_filters = filters if filters is not None else self._build_filters(params)
        all_filters = list(base_filters) if base_filters else []
        if self._has_soft_delete() and not include_deleted:
            all_filters.append(self.model.deleted_at.is_(None))

        if all_filters:
            query = query.where(and_(*all_filters))

        query = self.set_find_option(query, **kwargs)
        async with self._session_scope() as session:
            result = await session.execute(query)
            return list(result.scalars().all())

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
    detail_load_options = staticmethod(AssetItemRepository.detail_load_options)
    type_detail_load_options = staticmethod(AssetItemRepository.type_detail_load_options)
    tag_load_options = staticmethod(AssetItemRepository.tag_load_options)

    def _build_filters(self, params: Optional[AssetItemFilterParams]) -> list:
        return _build_asset_item_filters(self, params)

    def find(
        self,
        params: Optional[FilterParams] = None,
        filters: Optional[list[Callable]] = None,
        include_deleted: bool = False,
        **kwargs,
    ) -> list[AssetItemModel]:
        query = select(self.model).execution_options(populate_existing=True)
        base_filters = filters if filters is not None else self._build_filters(params)
        all_filters = list(base_filters) if base_filters else []
        if self._has_soft_delete() and not include_deleted:
            all_filters.append(self.model.deleted_at.is_(None))

        if all_filters:
            query = query.where(and_(*all_filters))

        query = self.set_find_option(query, **kwargs)
        with self._session_scope() as session:
            result = session.execute(query)
            return list(result.scalars().all())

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
