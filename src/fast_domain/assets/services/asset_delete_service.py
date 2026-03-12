from collections.abc import Awaitable, Callable
from typing import Optional

from repom import BaseRepository
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from fast_domain.assets.models.asset_item import AssetItemModel
from fast_domain.assets.repositories.asset_item import AssetItemRepository
from fast_domain.exceptions import ServiceError


class AsyncAssetDeleteService:
    """Owns asset soft delete behavior for async callers."""

    def __init__(
        self,
        session: AsyncSession,
        relation_cleanup: Optional[Callable[[int], Awaitable[None]]] = None,
    ):
        self.session = session
        self.asset_repo = AssetItemRepository(session=session)
        self.relation_cleanup = relation_cleanup

    async def soft_delete_asset(self, asset_id: int) -> Optional[AssetItemModel]:
        try:
            asset = await self.asset_repo.get_by_id(asset_id, include_deleted=False)
            if not asset:
                return None

            asset.soft_delete()

            if self.relation_cleanup is not None:
                await self.relation_cleanup(asset_id)

            await self.session.commit()
            return asset
        except Exception as exc:
            await self.session.rollback()
            raise ServiceError(f"Failed to soft delete asset {asset_id}: {exc}") from exc


class AssetDeleteService:
    """Owns asset soft delete behavior for sync callers."""

    def __init__(
        self,
        session: Session,
        relation_cleanup: Optional[Callable[[int], None]] = None,
    ):
        self.session = session
        self.asset_repo = BaseRepository(AssetItemModel, session=session)
        self.relation_cleanup = relation_cleanup

    def soft_delete_asset(self, asset_id: int) -> Optional[AssetItemModel]:
        try:
            asset = self.asset_repo.get_by_id(asset_id, include_deleted=False)
            if not asset:
                return None

            asset.soft_delete()

            if self.relation_cleanup is not None:
                self.relation_cleanup(asset_id)

            self.session.commit()
            return asset
        except Exception as exc:
            self.session.rollback()
            raise ServiceError(f"Failed to soft delete asset {asset_id}: {exc}") from exc
