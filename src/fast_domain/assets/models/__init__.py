"""Assets domain models"""

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType, AssetVerificationStatus
from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
from fast_domain.assets.models.asset_item_tag_link import AssetItemTagLinkModel
from fast_domain.assets.models.asset_item_image import AssetItemImageModel
from fast_domain.assets.models.asset_item_audio import AssetItemAudioModel
from fast_domain.assets.models.asset_item_video import AssetItemVideoModel
from fast_domain.assets.models.asset_item_verification_log import AssetItemVerificationLogModel
from fast_domain.assets.models.asset_item_voice import AssetItemVoiceModel
from fast_domain.assets.models.asset_item_youtube import AssetItemYoutubeModel
from fast_domain.assets.models.asset_item_link import AssetItemLinkModel

__all__ = [
    "AssetItemModel",
    "AssetType",
    "AssetVerificationStatus",
    "AssetItemTagModel",
    "AssetItemTagLinkModel",
    "AssetItemImageModel",
    "AssetItemAudioModel",
    "AssetItemVideoModel",
    "AssetItemVerificationLogModel",
    "AssetItemVoiceModel",
    "AssetItemYoutubeModel",
    "AssetItemLinkModel",
]
