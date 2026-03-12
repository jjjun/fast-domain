from typing import Any, Dict, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.assets.models.asset_item import AssetItemModel
from fast_domain.assets.repositories.asset_item import AssetItemRepository
from fast_domain.assets.serializers import serialize_asset_item
from fast_domain.assets.services.asset_identity_service import AssetIdentityService
from fast_domain.assets.strategies import StrategyFactory
from fast_domain.exceptions import (
    DuplicateResourceError,
    ResourceNotFoundError,
    ServiceError,
    ValidationError,
)


class AssetItemService:
    """Async lifecycle service for common asset operations."""

    def __init__(
        self,
        asset_repo: Optional[AssetItemRepository] = None,
        session: Optional[AsyncSession] = None,
    ):
        self.session = session
        self.asset_repo = asset_repo or AssetItemRepository(AssetItemModel, session=session)

    async def get_asset_by_id(
        self,
        asset_id: int,
        *,
        include_deleted: bool = False,
    ) -> Optional[AssetItemModel]:
        return await self.asset_repo.get_by_id(asset_id, include_deleted=include_deleted)

    async def get_asset_detail(
        self,
        asset_id: int,
        *,
        include_deleted: bool = False,
    ) -> Dict[str, Any]:
        asset = await self.get_asset_by_id(asset_id, include_deleted=include_deleted)
        if not asset:
            raise ResourceNotFoundError(f"Asset item {asset_id} not found")
        return serialize_asset_item(asset)

    async def update_asset(self, asset_id: int, update_model: Any) -> AssetItemModel:
        if self.session is None:
            raise ServiceError("Async session is required for asset updates")

        asset = await self.asset_repo.get_by_id(asset_id)
        if not asset:
            raise ResourceNotFoundError(f"Asset item {asset_id} not found")

        if asset.type.value != update_model.type:
            raise ValidationError(
                f"Asset type mismatch: expected '{asset.type.value}', got '{update_model.type}'"
            )

        try:
            strategy = StrategyFactory.get_strategy(update_model.type)
            update_data = update_model.model_dump(exclude_unset=True)
            strategy.validate_update(update_data)

            if getattr(update_model, "title", None):
                asset.title = update_model.title.strip()

            if hasattr(update_model, "note") and update_model.note is not None:
                asset.note = update_model.note

            strategy.apply_update(asset, update_data)

            identity_type, identity_key = AssetIdentityService.build_identity_for_asset(asset)
            await AssetIdentityService.ensure_unique_identity(
                self.asset_repo,
                identity_type,
                identity_key,
                exclude_asset_id=asset.id,
            )
            asset.identity_type = identity_type
            asset.identity_key = identity_key

            await self.asset_repo.save(asset)
            await self.session.commit()
            return asset
        except Exception as exc:
            await self.session.rollback()
            if isinstance(exc, (ResourceNotFoundError, ValidationError, DuplicateResourceError, ServiceError)):
                raise
            raise ServiceError(f"Failed to update asset {asset_id}: {exc}") from exc
