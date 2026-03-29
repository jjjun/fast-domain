from __future__ import annotations

from fast_domain.arq.invoke_bridge import register_invoke_task_crons
from fast_domain.assets.tasks.assets import _execute_verify_assets


async def verify_asset_job(ctx, asset_id: int) -> dict:
    """ARQ job entry point for post-create asset verification."""
    return _execute_verify_assets([asset_id], mode="all", source="arq")


def register_arq(registry) -> None:
    registry.job(verify_asset_job)
    register_invoke_task_crons(registry, package_names=["fast_domain.assets.tasks"])
