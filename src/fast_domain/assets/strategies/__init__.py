"""Asset type strategies and lazy factory."""

from typing import Dict, Optional

from fast_domain.assets.strategies.audio_strategy import AudioStrategy
from fast_domain.assets.strategies.base import AssetTypeStrategy
from fast_domain.assets.strategies.image_strategy import ImageStrategy
from fast_domain.assets.strategies.link_strategy import LinkStrategy
from fast_domain.assets.strategies.video_strategy import VideoStrategy
from fast_domain.assets.strategies.voice_strategy import VoiceStrategy
from fast_domain.assets.strategies.youtube_strategy import YoutubeStrategy
from fast_domain.config import config as fast_domain_config


class StrategyFactory:
    """Factory for creating asset strategies without import-time config side effects."""

    _strategies: Dict[str, AssetTypeStrategy] = {}

    @classmethod
    def get_strategy(cls, asset_type: str) -> AssetTypeStrategy:
        strategy = cls._strategies.get(asset_type)
        if strategy is None:
            strategy = cls._build_default_strategy(asset_type)
            cls._strategies[asset_type] = strategy
        return strategy

    @classmethod
    def register_strategy(cls, asset_type: str, strategy: AssetTypeStrategy) -> None:
        cls._strategies[asset_type] = strategy

    @classmethod
    def _build_default_strategy(cls, asset_type: str) -> AssetTypeStrategy:
        if asset_type == "audio":
            return AudioStrategy()
        if asset_type == "video":
            return VideoStrategy()
        if asset_type == "voice":
            return VoiceStrategy()
        if asset_type == "image":
            return ImageStrategy()
        if asset_type == "youtube":
            return YoutubeStrategy(
                api_key=cls._load_youtube_api_key(),
                metadata_fetcher=fast_domain_config.assets.youtube_metadata_fetcher,
            )
        if asset_type == "link":
            return LinkStrategy()
        raise ValueError(f"Unknown asset type: {asset_type}")

    @staticmethod
    def _load_youtube_api_key() -> Optional[str]:
        try:
            from fast_domain.config import config

            return config.assets.youtube_api_key
        except Exception:
            return None


__all__ = [
    "AssetTypeStrategy",
    "AudioStrategy",
    "VideoStrategy",
    "VoiceStrategy",
    "ImageStrategy",
    "LinkStrategy",
    "YoutubeStrategy",
    "StrategyFactory",
]
