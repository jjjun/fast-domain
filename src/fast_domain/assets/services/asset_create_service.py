from typing import Any, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from fast_domain.assets.models.asset_item import AssetItemModel
from fast_domain.assets.repositories.asset_item import AssetItemRepository
from fast_domain.assets.serializers import serialize_asset_item
from fast_domain.assets.strategies import StrategyFactory
from fast_domain.assets.services.asset_verification_dispatcher import AssetVerificationDispatcher
from fast_domain.exceptions import DuplicateResourceError, ServiceError, ValidationError


class AssetCreateService:
    """Async creation service for generic asset types."""

    def __init__(self, session: Optional[AsyncSession] = None):
        self.session = session
        self.asset_repo = AssetItemRepository(AssetItemModel, session=session)

    async def create_asset(self, asset_type: str, **kwargs: Any):
        if self.session is None:
            raise ServiceError("Async session is required for asset creation")

        strategy = StrategyFactory.get_strategy(asset_type)

        try:
            asset = await strategy.create_asset(service=self, **kwargs)
            await AssetVerificationDispatcher.enqueue_after_create(asset)
            return asset
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        except (ValidationError, DuplicateResourceError, ServiceError):
            raise
        except Exception as exc:
            raise ServiceError(f"Failed to create {asset_type} asset: {exc}") from exc

    async def create_asset_detail(self, asset_type: str, **kwargs: Any) -> dict[str, Any]:
        asset = await self.create_asset(asset_type, **kwargs)
        return serialize_asset_item(asset)
