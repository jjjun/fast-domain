from __future__ import annotations

from arq import cron
from arq.connections import RedisSettings

from fast_domain.assets.tasks.assets import _execute_verify_assets
from fast_domain.config import config as fast_domain_config


FAILED_RECHECK_LIMIT = 50
STALE_RECHECK_LIMIT = 100


async def verify_asset_job(ctx, asset_id: int) -> dict:
    """ARQ job entry point for post-create asset verification."""
    return _execute_verify_assets([asset_id], mode="all", source="arq")


async def verify_failed_assets_job(ctx) -> dict:
    """ARQ cron entry point to retry failed verification records."""
    return _execute_verify_assets(
        limit=FAILED_RECHECK_LIMIT,
        mode="failed",
        source="arq-cron",
    )


async def verify_stale_assets_job(ctx) -> dict:
    """ARQ cron entry point to re-check stale verified records."""
    return _execute_verify_assets(
        limit=STALE_RECHECK_LIMIT,
        mode="stale",
        source="arq-cron",
    )


def _build_cron_jobs() -> list:
    if not fast_domain_config.arq.cron_enabled:
        return []

    return [
        # Retry failed rows every hour with a bounded batch size.
        cron(verify_failed_assets_job, minute=0),
        # Re-check stale rows every day at 03:30.
        cron(verify_stale_assets_job, hour=3, minute=30),
    ]


class WorkerSettings:
    functions = [verify_asset_job, verify_failed_assets_job, verify_stale_assets_job]
    cron_jobs = _build_cron_jobs()
    redis_settings = RedisSettings(
        host=fast_domain_config.arq.redis_host,
        port=fast_domain_config.arq.redis_port,
        database=fast_domain_config.arq.redis_database,
    )
