from datetime import datetime
from typing import Optional

from pydantic import Field
from repom import AsyncBaseRepository, BaseRepository
from sqlalchemy import func, or_, select
from sqlalchemy.orm import joinedload, selectinload

from fast_domain.assets.models.asset_item import (
    AssetItemModel,
    AssetLicenseStatus,
    AssetType,
    AssetVisibility,
)
from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
from fast_domain.assets.tag_names import normalize_asset_tag_names
from fast_domain.repom import FilterParams


class AssetItemFilterParams(FilterParams):
    q: Optional[str] = Field(None, max_length=256)
    type: Optional[AssetType] = None
    source: Optional[list[str]] = None
    exclude_source: Optional[list[str]] = None
    tags: Optional[list[str]] = None
    license_status: Optional[AssetLicenseStatus] = None
    visibility: Optional[AssetVisibility] = None
    ids: Optional[list[int]] = None


def _build_asset_item_filters(repo, params: Optional[AssetItemFilterParams]) -> list:
    filters = []
    if params is None:
        return filters

    if params.ids:
        filters.append(repo.model.id.in_(params.ids))
    if params.q is not None:
        filters.append(
            or_(
                repo.model.title.contains(params.q, autoescape=True),
                repo.model.note.contains(params.q, autoescape=True),
            )
        )
    if params.type is not None:
        filters.append(repo.model.type == params.type)
    if params.license_status is not None:
        filters.append(repo.model.license_status == params.license_status)
    if params.visibility is not None:
        filters.append(repo.model.visibility == params.visibility)
    if params.source:
        filters.append(repo.model.source.in_(params.source))
    if params.exclude_source:
        filters.append(repo.model.source.notin_(params.exclude_source))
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
    def bulk_detail_load_options() -> list:
        """Load bulk-mutation response data without per-relationship queries."""
        return [
            joinedload(AssetItemModel.audio),
            joinedload(AssetItemModel.image),
            joinedload(AssetItemModel.video),
            joinedload(AssetItemModel.youtube),
            joinedload(AssetItemModel.link),
            joinedload(AssetItemModel.tags),
        ]

    def _build_filters(self, params: Optional[AssetItemFilterParams]) -> list:
        return _build_asset_item_filters(self, params)

    def _base_select(self):
        return super()._base_select().execution_options(populate_existing=True)

    async def _execute_scalars_unique(self, query) -> list[AssetItemModel]:
        if (
            self.session is not None
            and query.get_execution_options().get("populate_existing")
            and (self.session.new or self.session.dirty or self.session.deleted)
        ):
            # repom sessions run with autoflush=False; populate_existing would otherwise overwrite pending changes.
            await self.session.flush()
        return await super()._execute_scalars_unique(query)

    async def get_by_ids(
        self,
        asset_ids: list[int],
        *,
        options: Optional[list] = None,
    ) -> list[AssetItemModel]:
        """Load asset items for a bulk operation in one query."""
        return await self.find_by_ids(asset_ids, include_deleted=True, options=options)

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

    def _build_filters(self, params: Optional[AssetItemFilterParams]) -> list:
        return _build_asset_item_filters(self, params)

    def _base_select(self):
        return super()._base_select().execution_options(populate_existing=True)

    def _execute_scalars_unique(self, query) -> list[AssetItemModel]:
        if (
            self.session is not None
            and query.get_execution_options().get("populate_existing")
            and (self.session.new or self.session.dirty or self.session.deleted)
        ):
            # repom sessions run with autoflush=False; populate_existing would otherwise overwrite pending changes.
            self.session.flush()
        return super()._execute_scalars_unique(query)

    def get_by_identity(
        self,
        identity_type: str,
        identity_key: str,
        *,
        include_deleted: bool = False,
    ) -> Optional[AssetItemModel]:
        if not identity_type or not identity_key:
            return None

        return self.find_one(
            filters=[
                self.model.identity_type == identity_type,
                self.model.identity_key == identity_key,
            ],
            include_deleted=include_deleted,
        )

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
