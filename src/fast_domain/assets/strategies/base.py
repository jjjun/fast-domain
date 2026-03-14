"""Asset strategy base classes."""

from abc import ABC, abstractmethod
from typing import Any, Dict, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from fast_domain.assets.models.asset_item import AssetItemModel


class AssetTypeStrategy(ABC):
    """Base interface for asset-type-specific behavior.

    Concrete strategies own create-time validation, metadata enrichment, and
    type-specific update application for one asset type.
    """

    @abstractmethod
    async def create_asset(
        self,
        service: Any,
        title: Optional[str] = None,
        note: str = "",
        metadata: Optional[Dict[str, Any]] = None,
        **type_specific_params,
    ) -> "AssetItemModel":
        """Create an asset for this strategy.

        Args:
            service: Asset creation service instance that provides session and
                repository access.
            title: Optional asset title.
            note: Optional free-form note.
            metadata: Optional metadata dictionary supplied by the caller.
            **type_specific_params: Asset-type-specific fields such as file,
                dimensions, URLs, or duration values.

        Returns:
            The created asset model.
        """
        pass

    @abstractmethod
    def validate_create(self, data: Dict[str, Any]) -> None:
        """Validate create-time payload data for this asset type."""
        pass

    @abstractmethod
    def validate_update(self, data: Dict[str, Any]) -> None:
        """Validate update payload data for this asset type."""
        pass

    @abstractmethod
    def apply_update(self, asset_item, update_data: Dict[str, Any]) -> None:
        """Apply validated update fields to the asset's type-specific model."""
        pass

    def fetch_metadata(self, **kwargs) -> Optional[Dict[str, Any]]:
        """Fetch metadata synchronously when the strategy supports it."""
        return None

    async def fetch_metadata_async(self, **kwargs) -> Optional[Dict[str, Any]]:
        """Async wrapper for metadata fetching.

        Strategies can override this when they have a dedicated async path.
        """
        return self.fetch_metadata(**kwargs)
