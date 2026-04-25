from fast_domain.assets.services.asset_verification_service import (
    AssetVerificationService,
    serialize_verification_result,
)
from fast_domain.assets.tasks.assets.common import _parse_asset_ids
from repom.database import get_reusable_sync_transaction


def _execute_verify_assets(
    asset_ids: list[int] | None = None,
    *,
    limit: int | None = None,
    mode: str = "new",
    source: str = "scheduled",
    retry_after_days: int | None = None,
    max_retries: int | None = None,
    force: bool = False,
) -> dict:
    with get_reusable_sync_transaction() as session:
        service = AssetVerificationService(session=session)
        results = service.verify_assets(
            asset_ids=asset_ids,
            limit=limit,
            mode=mode,
            source=source,
            retry_after_days=retry_after_days,
            max_retries=max_retries,
            force=force,
        )

    return {
        "requested_ids": asset_ids or [],
        "mode": mode,
        "verified_count": sum(1 for result in results if result.status in {"verified", "mismatch"}),
        "failed_count": sum(1 for result in results if result.status == "verification_failed"),
        "results": [serialize_verification_result(result) for result in results],
    }


def _execute_verify_assets_balanced(
    *,
    limit: int,
    source: str = "scheduled",
) -> dict:
    with get_reusable_sync_transaction() as session:
        service = AssetVerificationService(session=session)
        results = service.verify_assets_balanced(limit=limit, source=source)

    return {
        "requested_ids": [],
        "mode": "balanced",
        "processed_count": sum(1 for result in results if result.status in {"verified", "mismatch"}),
        "failed_count": sum(1 for result in results if result.status == "verification_failed"),
        "results": [serialize_verification_result(result) for result in results],
    }


def _parse_verification_mode(mode: str) -> str:
    normalized = (mode or "").strip().lower()
    if normalized not in {"new", "failed", "stale", "all"}:
        raise ValueError("mode must be one of: new, failed, stale, all")
    return normalized


def verify(c, asset_ids: str = None, limit: int = None):
    """Verify audio and video metadata, optionally by explicit asset IDs."""
    parsed_ids = _parse_asset_ids(asset_ids) if asset_ids and str(asset_ids).strip() else None
    if parsed_ids:
        return _execute_verify_assets(parsed_ids, source="manual")
    if limit is None:
        return _execute_verify_assets_balanced(limit=100, source="manual")
    return _execute_verify_assets_balanced(limit=limit, source="manual")


def verify_failed(
    c,
    limit: int = 50,
    retry_after_days: int = None,
    max_retries: int = None,
    force: bool = False,
):
    """Retry failed asset verification records on a schedule."""
    return _execute_verify_assets(
        limit=limit,
        mode="failed",
        source="arq-cron",
        retry_after_days=retry_after_days,
        max_retries=max_retries,
        force=force,
    )
