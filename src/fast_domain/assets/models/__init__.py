"""Assets domain models"""

from fast_domain.assets.models.asset_item import (
    AssetItemModel,
    AssetLicenseStatus,
    AssetType,
    AssetVerificationStatus,
    AssetVisibility,
)
from fast_domain.assets.models.asset_item_audio import AssetItemAudioModel
from fast_domain.assets.models.asset_item_image import AssetItemImageModel
from fast_domain.assets.models.asset_item_job_log import AssetItemJobLogModel
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel
from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
from fast_domain.assets.models.asset_item_tag_link import AssetItemTagLinkModel
from fast_domain.assets.models.asset_item_verification_log import (
    AssetItemVerificationLogModel,
)
from fast_domain.assets.models.asset_item_video import AssetItemVideoModel
from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel

__all__ = [
    "AssetItemModel",
    "AssetLicenseStatus",
    "AssetType",
    "AssetVerificationStatus",
    "AssetVisibility",
    "AssetItemTagModel",
    "AssetItemTagLinkModel",
    "AssetItemImageModel",
    "AssetItemAudioModel",
    "AssetItemVideoModel",
    "AssetItemVerificationLogModel",
    "AssetItemJobLogModel",
    "AssetItemYoutubeModel",
    "AssetItemLinkModel",
]
