"""Repository helpers for :class:`AssetItemAudioModel` records."""

from repom import AsyncBaseRepository

from fast_domain.assets.models.asset_item_audio import AssetItemAudioModel


class AssetItemAudioRepository(AsyncBaseRepository[AssetItemAudioModel]):
    """Persistence helper tailored for :class:`AssetItemAudioModel`."""
