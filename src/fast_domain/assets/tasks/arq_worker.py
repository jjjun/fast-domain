from __future__ import annotations

from arq.connections import RedisSettings

from fast_domain.assets.tasks.assets import _execute_verify_assets
from fast_domain.config import config as fast_domain_config


async def verify_asset_job(ctx, asset_id: int) -> dict:
    """ARQ job entry point for post-create asset verification."""
    return _execute_verify_assets([asset_id], mode="all", source="arq")


class WorkerSettings:
    functions = [verify_asset_job]
    redis_settings = RedisSettings(
        host=fast_domain_config.arq.redis_host,
        port=fast_domain_config.arq.redis_port,
        database=fast_domain_config.arq.redis_database,
    )
