"""Asset strategy base classes."""

from abc import ABC, abstractmethod
from datetime import datetime
from typing import TYPE_CHECKING, Any, Callable, Dict, Optional

from fast_domain.exceptions import DuplicateResourceError, ServiceError, ValidationError

if TYPE_CHECKING:
    from fast_domain.assets.models.asset_item import AssetItemModel


class AssetTypeStrategy(ABC):
    """Base interface for asset-type-specific behavior.

    Concrete strategies own create-time validation and metadata enrichment for
    one asset type.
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

    async def prepare_file_backed_create_data(
        self,
        *,
        title: str,
        file: Any,
        type_data: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Normalize file-backed create input before upload."""
        prepared = dict(type_data)
        prepared["title"] = title
        return prepared

    def finalize_file_backed_create_data(
        self,
        data: Dict[str, Any],
        *,
        file_info: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Apply post-upload adjustments that depend on stored file info."""
        return data

    def build_detail_model(self, data: Dict[str, Any]) -> Any:
        """Build the type-specific detail model for persistence."""
        raise NotImplementedError("This strategy does not use file-backed detail model construction")

    def fetch_metadata(self, **kwargs) -> Optional[Dict[str, Any]]:
        """Fetch metadata synchronously when the strategy supports it."""
        return None

    async def fetch_metadata_async(self, **kwargs) -> Optional[Dict[str, Any]]:
        """Async wrapper for metadata fetching.

        Strategies can override this when they have a dedicated async path.
        """
        return self.fetch_metadata(**kwargs)

    async def _persist_asset_with_detail(
        self,
        *,
        service: Any,
        asset_item: "AssetItemModel",
        detail_model: Any,
    ) -> "AssetItemModel":
        """Persist the generic asset and one type-specific detail model."""
        service.session.add(asset_item)
        await service.session.flush()

        detail_model.asset_item_id = asset_item.id
        setattr(asset_item, asset_item.type.value, detail_model)
        service.session.add(detail_model)
        await service.session.commit()

        await service.session.refresh(asset_item)
        await service.session.refresh(detail_model)
        setattr(asset_item, asset_item.type.value, detail_model)
        return asset_item

    async def _rollback_with_optional_cleanup(
        self,
        *,
        service: Any,
        exc: Exception,
        message: str,
        cleanup: Optional[Callable[[], None]] = None,
    ) -> None:
        """Rollback the transaction and run best-effort cleanup."""
        await service.session.rollback()

        if cleanup is not None:
            try:
                cleanup()
            except Exception:
                pass

        if isinstance(exc, (ValidationError, DuplicateResourceError)):
            raise exc
        raise ServiceError(f"{message}: {exc}") from exc

    @staticmethod
    def _stamp_meta(metadata: Dict[str, Any], *, source: str) -> Dict[str, Any]:
        """Return a copy of metadata stamped with created_at and source."""
        meta = dict(metadata)
        meta.update(
            {
                "created_at": datetime.now().isoformat(),
                "source": source,
            }
        )
        return meta
