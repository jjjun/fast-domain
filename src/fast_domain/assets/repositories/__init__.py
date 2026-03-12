"""Assets domain repositories."""

from fast_domain.assets.repositories.asset_item import (
    AssetItemFilterParams,
    AssetItemRepository,
    SyncAssetItemRepository,
)
from fast_domain.assets.repositories.asset_item_audio import AssetItemAudioRepository
from fast_domain.assets.repositories.asset_item_tag import (
    AssetItemTagFilterParams,
    AssetItemTagRepository,
)
from fast_domain.assets.repositories.asset_item_video import AssetItemVideoRepository
from fast_domain.assets.repositories.asset_item_youtube import AssetItemYoutubeRepository

__all__ = [
    "AssetItemFilterParams",
    "AssetItemRepository",
    "SyncAssetItemRepository",
    "AssetItemAudioRepository",
    "AssetItemTagFilterParams",
    "AssetItemTagRepository",
    "AssetItemVideoRepository",
    "AssetItemYoutubeRepository",
]
