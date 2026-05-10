import os
from dataclasses import dataclass


def apply_asset_env_overrides(config: dataclass) -> None:
    """Apply opt-in asset runtime overrides from environment variables."""
    if not hasattr(config, "assets"):
        return

    youtube_api_key = os.getenv("FAST_DOMAIN_YOUTUBE_API_KEY")
    if youtube_api_key:
        config.assets.youtube_api_key = youtube_api_key

    raw_retention_days = os.getenv("FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS")
    if raw_retention_days is None:
        return

    try:
        retention_days = int(raw_retention_days)
    except ValueError as exc:
        raise ValueError(
            "FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS must be an integer"
        ) from exc
    if retention_days < 0:
        raise ValueError(
            "FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS must be greater than or equal to 0"
        )
    config.assets.purge_retention_days = retention_days
