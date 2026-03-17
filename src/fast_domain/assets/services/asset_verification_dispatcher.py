from __future__ import annotations

import logging

from fast_domain.assets.models.asset_item import AssetItemModel, AssetType
from fast_domain.config import config as fast_domain_config

logger = logging.getLogger(__name__)


class AssetVerificationDispatcher:
    """Queue asset verification jobs without breaking create flows."""

    @classmethod
    def should_enqueue(cls, asset: AssetItemModel) -> bool:
        return asset.type in {AssetType.AUDIO, AssetType.VIDEO}

    @classmethod
    async def enqueue_after_create(cls, asset: AssetItemModel) -> bool:
        if not cls.should_enqueue(asset):
            return False
        if not fast_domain_config.arq.enable:
            logger.info(
                "Asset verification job was not enqueued because arq is disabled: asset_id=%s",
                asset.id,
            )
            return False

        try:
            from fast_domain.arq import get_redis_pool

            redis = await get_redis_pool()
            await redis.enqueue_job("verify_asset_job", asset_id=asset.id)
            return True
        except Exception as exc:
            logger.warning("Failed to enqueue verification job for asset_id=%s: %s", asset.id, exc)
            return False
