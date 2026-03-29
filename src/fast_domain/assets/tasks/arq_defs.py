from __future__ import annotations

from fast_domain.assets.tasks.assets import _execute_verify_assets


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


def register_arq(registry) -> None:
    registry.job(verify_asset_job)
    registry.job(verify_failed_assets_job)
    registry.job(verify_stale_assets_job)
    registry.cron(verify_failed_assets_job, minute=0)
    registry.cron(verify_stale_assets_job, hour=3, minute=30)
