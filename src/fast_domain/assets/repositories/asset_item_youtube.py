"""Repository helpers for :class:`AssetItemYoutubeModel` records."""

from repom import AsyncBaseRepository

from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel


class AssetItemYoutubeRepository(AsyncBaseRepository[AssetItemYoutubeModel]):
    """Persistence helper tailored for :class:`AssetItemYoutubeModel`."""
