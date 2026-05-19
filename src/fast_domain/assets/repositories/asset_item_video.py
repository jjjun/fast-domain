"""Repository helpers for :class:`AssetItemVideoModel` records."""

from repom import AsyncBaseRepository

from fast_domain.assets.models.asset_item_video import AssetItemVideoModel


class AssetItemVideoRepository(AsyncBaseRepository[AssetItemVideoModel]):
    """Persistence helper tailored for :class:`AssetItemVideoModel`."""
