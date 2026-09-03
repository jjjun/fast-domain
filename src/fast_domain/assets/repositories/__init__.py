"""Assets domain repositories."""

from fast_domain.assets.repositories.asset_item import (
    AssetItemFilterParams,
    AssetItemRepository,
    SyncAssetItemRepository,
)
from fast_domain.assets.repositories.asset_item_audio import AssetItemAudioRepository
from fast_domain.assets.repositories.asset_item_job_log import (
    AssetItemJobLogFilterParams,
    AssetItemJobLogRepository,
)
from fast_domain.assets.repositories.asset_item_tag import (
    AssetItemTagFilterParams,
    AssetItemTagRepository,
)
from fast_domain.assets.repositories.asset_item_video import AssetItemVideoRepository
from fast_domain.assets.repositories.asset_link_helpers import (
    build_asset_link_filters,
    bulk_delete_asset_links_by_parent_ids,
    find_asset_link_by_parent_and_role,
    find_asset_link_map_by_parent_id,
    find_asset_link_map_by_parent_ids_and_role,
)

__all__ = [
    "AssetItemFilterParams",
    "AssetItemRepository",
    "SyncAssetItemRepository",
    "AssetItemAudioRepository",
    "AssetItemJobLogFilterParams",
    "AssetItemJobLogRepository",
    "AssetItemTagFilterParams",
    "AssetItemTagRepository",
    "AssetItemVideoRepository",
    "build_asset_link_filters",
    "bulk_delete_asset_links_by_parent_ids",
    "find_asset_link_by_parent_and_role",
    "find_asset_link_map_by_parent_id",
    "find_asset_link_map_by_parent_ids_and_role",
]
