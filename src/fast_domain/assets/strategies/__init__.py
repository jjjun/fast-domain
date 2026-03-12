"""Asset type strategies and lazy factory."""

from importlib import import_module
from typing import Dict, Optional

from fast_domain.assets.strategies.base import AssetTypeStrategy
from fast_domain.config import config as fast_domain_config

_STRATEGY_SPECS = {
    "audio": ("fast_domain.assets.strategies.audio_strategy", "AudioStrategy"),
    "video": ("fast_domain.assets.strategies.video_strategy", "VideoStrategy"),
    "voice": ("fast_domain.assets.strategies.voice_strategy", "VoiceStrategy"),
    "image": ("fast_domain.assets.strategies.image_strategy", "ImageStrategy"),
    "youtube": ("fast_domain.assets.strategies.youtube_strategy", "YoutubeStrategy"),
    "link": ("fast_domain.assets.strategies.link_strategy", "LinkStrategy"),
}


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
        if asset_type in {"audio", "video", "voice", "image", "link"}:
            return cls._instantiate_strategy(asset_type)
        if asset_type == "youtube":
            strategy_cls = cls._load_strategy_class(asset_type)
            return strategy_cls(
                api_key=cls._load_youtube_api_key(),
                metadata_fetcher=fast_domain_config.assets.youtube_metadata_fetcher,
            )
        raise ValueError(f"Unknown asset type: {asset_type}")

    @staticmethod
    def _load_strategy_class(asset_type: str):
        module_name, class_name = _STRATEGY_SPECS[asset_type]
        module = import_module(module_name)
        return getattr(module, class_name)

    @classmethod
    def _instantiate_strategy(cls, asset_type: str) -> AssetTypeStrategy:
        strategy_cls = cls._load_strategy_class(asset_type)
        return strategy_cls()

    @staticmethod
    def _load_youtube_api_key() -> Optional[str]:
        try:
            from fast_domain.config import config

            return config.assets.youtube_api_key
        except Exception:
            return None


__all__ = [
    "AssetTypeStrategy",
    "StrategyFactory",
]
