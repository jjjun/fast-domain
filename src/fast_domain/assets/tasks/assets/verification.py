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
    mode: str = "pending",
    source: str = "scheduled",
) -> dict:
    with get_reusable_sync_transaction() as session:
        service = AssetVerificationService(session=session)
        results = service.verify_assets(
            asset_ids=asset_ids,
            limit=limit,
            mode=mode,
            source=source,
        )

    return {
        "requested_ids": asset_ids or [],
        "mode": mode,
        "verified_count": sum(1 for result in results if result.status in {"verified", "mismatch"}),
        "failed_count": sum(1 for result in results if result.status == "verification_failed"),
        "results": [serialize_verification_result(result) for result in results],
    }


def _parse_verification_mode(mode: str) -> str:
    normalized = (mode or "").strip().lower()
    if normalized not in {"pending", "failed", "stale", "all"}:
        raise ValueError("mode must be one of: pending, failed, stale, all")
    return normalized


def verify(c, asset_ids: str = None, limit: int = None, mode: str = "pending"):
    """Verify audio and video metadata, optionally by explicit asset IDs."""
    parsed_ids = _parse_asset_ids(asset_ids) if asset_ids and str(asset_ids).strip() else None
    return _execute_verify_assets(
        parsed_ids,
        limit=limit,
        mode=_parse_verification_mode(mode),
        source="manual",
    )


def verify_failed(c):
    """Retry failed asset verification records on a schedule."""
    return _execute_verify_assets(
        limit=50,
        mode="failed",
        source="arq-cron",
    )


def verify_stale(c):
    """Re-check stale verified asset records on a schedule."""
    return _execute_verify_assets(
        limit=100,
        mode="stale",
        source="arq-cron",
    )
